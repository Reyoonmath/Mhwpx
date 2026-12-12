"""Keep Hancom and the manifest in the parent. Split only independent TikZ work."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf as pdf

from .drawing import FIGURE_ERRORS
from .hwp_worker import NO_WINDOW
from .package import write_json
from .render import compose


def _job(drawing, output):
    return {
        "folder": str(drawing.folder.resolve()),
        "plan": drawing.plan,
        "width": drawing.width,
        "height": drawing.height,
        "style": drawing.style,
        "labels": drawing.labels,
        "target": list(drawing.target_ink) if drawing.target_ink is not None else None,
        "output": str(output.resolve()),
    }


def _worker(request):
    data = json.loads(request.read_text(encoding="utf-8"))
    for job in data["jobs"]:
        probes = {}
        try:
            target = None if job["target"] is None else pdf.Rect(job["target"])
            pixels = compose(Path(job["folder"]), job["plan"], job["width"], job["height"],
                             job["style"], job["labels"], data["compiler"],
                             target_ink=target, probe_cache=probes)
            result = {"pixels": pixels, "labels": job["labels"],
                      "probes": [[scale, list(box)] for scale, box in probes.items()]}
        except FIGURE_ERRORS as exc:
            result = {"error": str(exc)}
        write_json(Path(job["output"]), result)


def _local(drawing, engine, compiler):
    try:
        return drawing.compose_assets(engine, compiler)
    except FIGURE_ERRORS as exc:
        return exc


def finish_drawings(drawings, fonts, compiler, records, workers, scratch, manifest):
    """Return results or per-figure errors in original order. No PDF objects cross processes."""
    engines, completed = {}, {}
    for key, drawing in drawings.items():
        try:
            engines[key] = drawing.verify_labels(fonts, records)
        except FIGURE_ERRORS as exc:
            completed[key] = exc

    info = manifest["composition"] = {"workers": 1 if engines else 0}
    executable = shutil.which(compiler) if compiler and workers == 2 and len(engines) > 1 else None
    external = {}
    if executable and (os.cpu_count() or 1) > 1 and not getattr(sys, "frozen", False):
        # One extra process, plus the caller. A private request directory cannot
        # collide with any user-chosen figure or label identifier.
        work = scratch / ".composition"
        try:
            work.mkdir()
            request = work / "jobs.json"
            external = {key: work / f"{i}.json" for i, key in enumerate(list(engines)[1::2])}
            write_json(request, {"compiler": str(Path(executable).resolve()),
                                 "jobs": [_job(drawings[k], path) for k, path in external.items()]})
            proc = subprocess.Popen(
                [sys.executable, "-B", "-m", "figureprep.composition", str(request.resolve())],
                cwd=Path(__file__).resolve().parents[1], creationflags=NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except (OSError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            info["fallback"] = str(exc)
            external = {}
        else:
            info["workers"] = 2
            with proc:
                try:
                    for key in engines:
                        if key not in external:
                            completed[key] = _local(drawings[key], engines[key], compiler)
                    code = proc.wait(timeout=1200 * len(external))
                    if code:
                        info["worker_exit_code"] = code
                except subprocess.TimeoutExpired:
                    info["fallback"] = "합성 워커 시간 초과"
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

    for key, engine in engines.items():
        if key in completed:
            continue
        drawing = drawings[key]
        if key in external:
            try:
                record = json.loads(external[key].read_text(encoding="utf-8"))
                if "error" in record:
                    completed[key] = ValueError(record["error"])
                else:
                    probes = {unit: pdf.Rect(box) for unit, box in record["probes"]}
                    drawing.labels = record["labels"]
                    completed[key] = drawing.result(engine, record["pixels"], probes)
                continue
            except FIGURE_ERRORS:
                # A crashed child may have already committed other figures.
                info.setdefault("serial_retries", []).append(key)
        completed[key] = _local(drawing, engine, compiler)
    return {key: completed[key] for key in drawings}


if __name__ == "__main__":
    _worker(Path(sys.argv[1]))
