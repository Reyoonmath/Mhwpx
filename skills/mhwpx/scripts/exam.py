"""Render source pages, build an editable exam, and independently inspect the saved package."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pymupdf as pdf
from diagnostics import page_diagnostics
from figureprep.composition import finish_drawings
from figureprep.drawing import export_drawing_labels, prepare_drawing
from figureprep.hwp_worker import NO_WINDOW, native_export
from figureprep.render import drawing_view_box, program, validate_drawing, validate_geometry
from figureprep.style import font_info, plan_profile, style_config
from lxml import etree as E
from model import content_strings, load_exam, read_json
from proof import check_document

HERE = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def record(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def render_pages(path, folder, exam=None):
    folder.mkdir(parents=True, exist_ok=False)
    with pdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("A readable, unlocked PDF is required")
        pages = []
        for i, page in enumerate(doc, 1):
            # A phone photo may itself be declared thousands of points wide.
            scale = min(2.5, 2200 / max(page.rect.width, page.rect.height))
            page.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False).save(folder / f"page-{i:03}.png")
            text = page.get_text(sort=True)
            (folder / f"page-{i:03}.txt").write_text(text, encoding="utf8")
            pages.append(
                {
                    "page": i,
                    "text_chars": len(text.strip()),
                    "text_sha256": digest(folder / f"page-{i:03}.txt"),
                    "box": list(page.rect),
                    "png_sha256": digest(folder / f"page-{i:03}.png"),
                }
            )
            if exam is not None and len(doc) == len(exam["pages"]):
                pages[-1].update(columns=exam["pages"][i - 1], findings=page_diagnostics(exam, page, i))
    result = {"sha256": digest(path), "pages": pages}
    record(folder / "pages.json", result)
    return result


def measure(exam, work):
    scripts = list(
        dict.fromkeys(s for text in content_strings(exam) for s in re.findall(r"\$([^$]+)\$", text))
    )
    root = E.Element("equations")
    if scripts:
        spec = work / "equation-input.json"
        record(spec, {"samples": [{"id": f"EQ{i:04}", "script": s} for i, s in enumerate(scripts)]})
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(HERE / "equations.ps1"),
                "-Spec",
                str(spec),
                "-OutputStem",
                str(work / "probe"),
            ],
            check=False,
            capture_output=True,
            creationflags=NO_WINDOW,
            timeout=240 + len(scripts) * 5,
        )
        if result.returncode:
            raise RuntimeError(
                "Hancom equation measurement failed: " + result.stderr.decode(errors="replace")[-2500:]
            )
        probe = read_json(work / "probe.json")
        if (
            not probe["input_preserved"]
            or not probe["reopened_in_hancom"]
            or probe["spec_sha256"] != digest(spec)
            or probe["hwpx_sha256"] != digest(work / "probe.hwpx")
            or probe["pdf_sha256"] != digest(work / "probe.pdf")
        ):
            raise ValueError("Hancom equation measurements do not match the current files")
        with ZipFile(work / "probe.hwpx") as z:
            samples = E.fromstring(z.read("Contents/section0.xml")).findall(".//{*}equation")
        if [eq.findtext("{*}script") for eq in samples] != scripts:
            raise ValueError(
                "Hancom equation round-trip differs from the manuscript. Check equation syntax."
            )
        root.extend(samples)
    (work / "equations.xml").write_bytes(E.tostring(root, encoding="utf8"))


def input_hashes(source, manuscript, exam):
    return {
        "source_sha256": digest(source),
        "manuscript_sha256": digest(manuscript),
        "drawing_inputs": {
            key: {
                name: digest(manuscript.parent / "figures" / key / name)
                for name in ("plan.json", "geometry.tikz")
            }
            for key in exam.get("figures", {})
        },
    }


def draw(exam, manuscript, work, workers=2):
    store = work / "drawings"
    store.mkdir()
    figures = exam.get("figures", {})
    if not figures:
        record(work / "drawings.json", [])
        return {"workers": 0}

    compiler = program("tectonic")
    prepared, results, info = {}, [], {}
    fonts = None
    with TemporaryDirectory(dir=store) as temp:
        scratch = Path(temp)
        for key, item in figures.items():
            src = manuscript.parent / "figures" / key
            plan = read_json(src / "plan.json")
            width = item["width_mm"] * 72 / 25.4
            style = style_config(None, item["width_mm"], plan_profile(plan, standalone=True))
            if fonts is None:
                fonts = {k: font_info(style[k]) for k in ("math_font", "korean_font")}
            left, top, right, bottom = drawing_view_box(plan)
            margin = style["margin_bp"] if "view_box" in plan else 0
            if width <= 2 * margin:
                raise ValueError(f"{key}: print width too small for the drawing margins")
            height = (width - 2 * margin) * (bottom - top) / (right - left) + 2 * margin
            folder = store / key
            folder.mkdir()
            prepared[key] = prepare_drawing(folder, src, plan, width, height, style, fonts, scratch / key)

        records = export_drawing_labels(prepared.values())
        finished = finish_drawings(prepared, fonts, compiler, records, workers, scratch, info)
        failures = {k: str(v) for k, v in finished.items() if isinstance(v, Exception)}
        if failures:
            record(work / "drawing-errors.json", failures)
            raise ValueError(f"Review the following drawings: {failures}")
        for key, result in finished.items():
            file = store / f"q{key}.png"
            file.write_bytes(result["png"].read_bytes())
            results.append(
                {
                    "number": key,
                    "file": file.name,
                    "width_mm": figures[key]["width_mm"],
                    "height_mm": result["height_bp"] * 25.4 / 72,
                    "sha256": digest(file),
                    "labels": result["labels"],
                    "label_worker_pid": (result["engine"] or {}).get("process_id"),
                }
            )
    record(work / "drawings.json", results)
    return info["composition"]


def preflight(args):
    """Validate the transcription and drawing inputs without Windows fonts, COM or TeX."""
    manuscript = args.manuscript.resolve()
    before = digest(manuscript)
    exam = load_exam(manuscript)
    inputs = input_hashes(args.pdf, manuscript, exam)
    if exam.get("source_sha256") != inputs["source_sha256"]:
        raise ValueError("source_sha256 does not match the input PDF")
    if before != inputs["manuscript_sha256"]:
        raise ValueError("The manuscript changed during preflight")
    with pdf.open(args.pdf) as source:
        if source.needs_pass or not len(source):
            raise ValueError("A readable, unlocked source is required")
    for key in exam.get("figures", {}):
        folder = manuscript.parent / "figures" / key
        try:
            plan = read_json(folder / "plan.json")
            plan_profile(plan, standalone=True)
            validate_drawing(plan)
            validate_geometry((folder / "geometry.tikz").read_text(encoding="utf-8-sig"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Drawing {key}: {exc}") from exc
    return exam, inputs


def build(args):
    manuscript = args.manuscript.resolve()
    exam, inputs = preflight(args)
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    composition = draw(exam, manuscript, work, args.workers)
    measure(exam, work)
    subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(HERE / "compose.py"), str(manuscript), str(work)],
        check=True,
    )
    candidate, saved, printed = work / "candidate.hwpx", work / "exam.hwpx", work / "print.pdf"
    native = native_export([(candidate, printed, saved)])[0]
    if native["status"] != "exported":
        raise RuntimeError(native)
    counts = check_document(exam, work)
    review = render_pages(printed, work / "review", exam)
    pages = len(review["pages"])
    if pages != native["pages"] or pages != len(exam["pages"]):
        raise ValueError(
            f"Page mismatch: manuscript {len(exam['pages'])}, Hancom {native['pages']}, "
            f"PDF {pages}. Check overflow and build in a new directory."
        )
    if inputs != input_hashes(args.pdf, manuscript, exam):
        raise ValueError("Input PDF, manuscript or drawing changed during production")
    record(
        work / "checks.json",
        {
            **inputs,
            **counts,
            "reopened": True,
            "native": native,
            "composition": composition,
            "hwpx_sha256": digest(saved),
            "pdf_sha256": review["sha256"],
            "review_sha256": digest(work / "review" / "pages.json"),
            "review_hints": sum(len(row["findings"]) for row in review["pages"]),
            "pages": pages,
            "questions": len(exam["questions"]),
            "visual_review": "pending",
        },
    )
    print(saved)


def verify(args):
    """Recheck a build before delivery without starting another native session."""
    work = args.out.resolve()
    checks = read_json(work / "checks.json")
    exam = load_exam(args.manuscript)
    expected = input_hashes(args.pdf, args.manuscript, exam)
    expected.update(
        hwpx_sha256=digest(work / "exam.hwpx"),
        pdf_sha256=digest(work / "print.pdf"),
        review_sha256=digest(work / "review" / "pages.json"),
    )
    for key, value in expected.items():
        if checks.get(key) != value:
            raise ValueError(f"Build changed or missing evidence: {key}")
    review = read_json(work / "review" / "pages.json")
    if (
        not checks["reopened"]
        or review["sha256"] != checks["pdf_sha256"]
        or len(review["pages"]) != len(exam["pages"])
        or checks["pages"] != len(exam["pages"])
    ):
        raise ValueError("Inconsistent PDF review record")
    for i, row in enumerate(review["pages"], 1):
        if (
            row["page"] != i
            or row["columns"] != exam["pages"][i - 1]
            or row["png_sha256"] != digest(work / "review" / f"page-{i:03}.png")
            or row["text_sha256"] != digest(work / "review" / f"page-{i:03}.txt")
        ):
            raise ValueError(f"Review page {i} changed")
    print(f"Files match. Visual review is separate. See {work / 'review' / 'pages.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    commands = {
        "inspect": "Export input pages, text and source hash to a new folder.",
        "preflight": "Check the PDF, manuscript and drawing inputs without Hancom or TeX.",
        "build": "Create editable HWPX and review files in a new folder.",
        "verify": "Compare inputs and outputs against an existing build.",
    }
    for cmd, description in commands.items():
        sub = subs.add_parser(cmd, help=description)
        sub.add_argument("pdf", type=Path)
        if cmd != "preflight":
            sub.add_argument("--out", type=Path, required=True)
        if cmd != "inspect":
            sub.add_argument("manuscript", type=Path)
        if cmd == "build":
            sub.add_argument(
                "--workers",
                type=int,
                choices=[1, 2],
                default=2,
                help="Parallel TikZ workers only. Hancom remains serial.",
            )
    args = parser.parse_args()
    if args.action == "inspect":
        print(render_pages(args.pdf, args.out)["sha256"])
    elif args.action == "preflight":
        exam, inputs = preflight(args)
        print(
            json.dumps(
                {
                    "source_sha256": inputs["source_sha256"],
                    "planned_pages": len(exam["pages"]),
                    "questions": len(exam["questions"]),
                    "figures": len(inputs["drawing_inputs"]),
                }
            )
        )
    elif args.action == "verify":
        verify(args)
    else:
        build(args)


if __name__ == "__main__":
    main()
