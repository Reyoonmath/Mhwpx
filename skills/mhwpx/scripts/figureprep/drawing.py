"""Prepare each drawing independently, export its native labels with the document, then compose it."""

import shutil
import subprocess
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

import pymupdf as pdf

from .hwp_worker import native_export
from .labels import crop_label, label_hwpx
from .package import NS, element, write_json, xml
from .render import (
    compose,
    validate_drawing,
    validate_geometry,
    validate_plan,
)
from .style import label_size

FIGURE_ERRORS = (ValueError, RuntimeError, KeyError, OSError, TypeError, IndexError, OverflowError,
                 AttributeError, BadZipFile, subprocess.SubprocessError)


@dataclass
class PreparedDrawing:
    folder: Path
    plan: dict
    style: dict
    width: float
    height: float
    target_ink: pdf.Rect | None
    labels: list
    label_jobs: list
    probes: dict

    @property
    def native_jobs(self):
        return [*self.label_jobs, *self.probes.values()]

    def finish(self, fonts, compiler, records):
        return self.compose_assets(self.verify_labels(fonts, records), compiler)

    def verify_labels(self, fonts, records):
        sizes = {}
        for key, (_, path) in self.probes.items():
            record = records[path]
            if record["status"] != "exported":
                raise ValueError(f"기준 글자 크기를 측정할 수 없습니다. {record.get('reason', '')}")
            with pdf.open(path) as document:
                trace = document[0].get_texttrace()
                if len(trace) != 1 or len(trace[0]["chars"]) != 1:
                    raise ValueError("기준 글리프 판독 실패")
                sizes[key] = trace[0]["size"]

        engine = None
        for label, job in zip(self.labels, self.label_jobs, strict=True):
            hwpx, path, normalized = job[:3]
            record = records[path]
            if record["status"] != "exported":
                raise ValueError(f"{label['label_id']}: {record.get('reason')}")
            engine = record
            kind = label.get("kind", "math")
            if kind == "math":
                with ZipFile(normalized) as archive:
                    equation = xml(archive.read("Contents/section0.xml")).find(".//hp:equation", NS)
                    if equation is None or element(equation, "script").text.strip() != label["script"].strip():
                        raise ValueError(f"한글 저장 후 수식 변경: {label['label_id']}")
                    size = element(equation, "sz")
                    label["native_object"] = {
                        "size_hwpunit": {k: int(size.get(k)) for k in ("width", "height")},
                        "baseline_percent": int(equation.get("baseLine")),
                    }
            shutil.copyfile(normalized, hwpx)
            crop = hwpx.with_suffix(".pdf")
            label.update(crop_label(path, crop, label, self.style, fonts, sizes[kind, label["size_pt"]]))
            label.update(hwpx=hwpx.relative_to(self.folder).as_posix(),
                         asset=crop.relative_to(self.folder).as_posix())
        if self.labels:
            label_hwpx(self.labels, self.folder / "labels.hwpx", self.style, fonts)
        return engine

    def compose_assets(self, engine, compiler):
        probes = {}
        pixels = compose(self.folder, self.plan, self.width, self.height, self.style, self.labels, compiler,
                         target_ink=self.target_ink, probe_cache=probes)
        return self.result(engine, pixels, probes)

    def result(self, engine, pixels, probes):
        write_json(self.folder / "labels.json", self.labels)
        return {
            "width_bp": self.width, "height_bp": self.height, "png": self.folder / "insert.png",
            "pixels": pixels, "labels": len(self.labels), "placed_labels": self.labels,
            "engine": engine, "construction": self.plan["construction"], "ink_probes": probes,
        }


def prepare_drawing(folder, source, plan, width, height, style, fonts, scratch, *,
                    source_record=None, target_ink=None):
    if source_record is None:
        validate_drawing(plan)
    else:
        validate_plan(plan, source_record)
    geometry = source / "geometry.tikz"
    validate_geometry(geometry.read_text(encoding="utf-8-sig"))
    shutil.copyfile(geometry, folder / "geometry.tikz")
    write_json(folder / "plan.json", plan)
    assets = folder / "labels"
    assets.mkdir()
    labels = deepcopy(plan["labels"])
    label_jobs = []
    probes = {}
    probe_dir = scratch / "probes"
    if labels:
        probe_dir.mkdir(parents=True)
    for label in labels:
        lid = label["label_id"]
        kind = label.get("kind", "math")
        size = label_size(label, style)
        label["size_pt"] = size
        hwpx = assets / (lid + ".hwpx")
        job = (hwpx, scratch / (lid + ".pdf"), scratch / (lid + ".hwpx"))
        if kind == "math":
            # EquationCreate starts with a blank document; the saved and reopened
            # HWPX is copied to the final asset path after script verification.
            job += ({"script": label["script"], "size": round(size * 100), "font": fonts["math_font"]["family"]},)
        else:
            label_hwpx([label], hwpx, style, fonts)
        label_jobs.append(job)
        key = (kind, size)
        if key not in probes:
            base = probe_dir / str(len(probes))
            probe = {"source": "가" if kind == "text" else "x", "kind": kind, "script": "x", "size_pt": size}
            label_hwpx([probe], base.with_suffix(".hwpx"), style, fonts)
            probes[key] = (base.with_suffix(".hwpx"), base.with_suffix(".pdf"))
    return PreparedDrawing(folder, plan, style, width, height, target_ink, labels, label_jobs, probes)


def export_drawing_labels(drawings):
    """One native request in document order. A task's PDF path also identifies its figure."""
    groups = [drawing.native_jobs for drawing in drawings if drawing.label_jobs]
    jobs = [job for group in groups for job in group]
    if not jobs:
        return {}
    records = native_export(jobs, partial=True)
    by_pdf = {job[1]: record for job, record in zip(jobs, records, strict=True)}

    def retry(group):
        try:
            for job in group:
                for path in job[1:3]:
                    path.unlink(missing_ok=True)
            retried = native_export(group, partial=True)
            by_pdf.update((job[1], record) for job, record in zip(group, retried, strict=True))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            for job in group:
                by_pdf[job[1]] = {"status": "failed", "reason": str(exc)}

    # Keep completed figures. An interrupted figure needs all its labels and probes from one instance.
    waiting = []
    for group in groups:
        states = {by_pdf[job[1]]["status"] for job in group}
        if states == {"unstarted"}:
            waiting.append(group)
        elif states.intersection({"interrupted", "unstarted"}) or any(
                by_pdf[job[1]].get("retryable") for job in group):
            retry(group)
    if waiting:
        retry([job for group in waiting for job in group])
        # If this worker also stopped, isolate the affected figure and its remaining tail.
        for group in waiting:
            if any(by_pdf[job[1]]["status"] in ("interrupted", "unstarted") or
                   by_pdf[job[1]].get("retryable") for job in group):
                retry(group)
    return by_pdf


def render_drawing(folder, source, plan, width, height, style, fonts, compiler, *,
                   source_record=None, target_ink=None):
    """Render a standalone preview using the same label and composition path as a document."""
    with TemporaryDirectory(dir=folder) as temp:
        drawing = prepare_drawing(folder, source, plan, width, height, style, fonts, Path(temp) / "native",
                                  source_record=source_record, target_ink=target_ink)
        return drawing.finish(fonts, compiler, export_drawing_labels([drawing]))
