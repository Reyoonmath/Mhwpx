"""Final-size TikZ composition and print-ink fitting."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf
from PIL import Image, ImageDraw

from .geometry import label_position, resolve_points
from .hwp_worker import NO_WINDOW
from .hwp_worker import HwpRegistrationError as HwpRegistrationError
from .hwp_worker import native_export as native_export
from .labels import SHELL as SHELL
from .labels import crop_label as crop_label
from .labels import glyph_outline as glyph_outline
from .labels import ink_bounds as ink_bounds
from .labels import label_hwpx as label_hwpx
from .labels import white_label as white_label
from .print_size import HEIGHT_TOL_MM, MM_PER_BP, WIDTH_TOL_MM, ink_box
from .style import DEFAULT as DEFAULT
from .style import EXAM as EXAM
from .style import ROOT
from .style import font_info as font_info
from .style import label_size as label_size
from .style import style_config as style_config


def program(name):
    env = os.getenv("FIGUREPREP_" + name.upper())
    local = ROOT.parent / ".runtime" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    found = env or (str(local) if local.is_file() else shutil.which(name))
    if not found:
        raise FileNotFoundError(f"{name} 실행 파일이 필요합니다.")
    return found


def validate_plan(plan, r):
    if any(plan[k] != r[k] for k in ("source_sha256", "context_sha256", "view_sha256")):
        raise ValueError("원본 이미지·표시 영역 또는 문제 문맥이 편집 원본과 달라졌습니다.")
    validate_drawing(plan)


def _coordinate_pair(values, field, label_id):
    if (not isinstance(values, (list, tuple)) or len(values) != 2 or
            not all(type(v) in (float, int) and math.isfinite(v) for v in values)):
        raise ValueError(f"표기 {label_id}의 {field}에는 좌표 두 개가 필요합니다.")


def validate_drawing(plan):
    if plan.get("issues"):
        raise ValueError("작도안 검수 항목: " + " / ".join(map(str, plan["issues"])))
    w, h = plan["canvas"]
    if min(w, h) <= 0 or not plan.get("construction"):
        raise ValueError("작도 범위 또는 근거가 없습니다.")
    drawing_view_box(plan)
    points = resolve_points(plan.get("points", {}))
    names = set()
    for label in plan["labels"]:
        k = label["label_id"]
        if (not isinstance(k, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", k)
                or k.casefold() in names or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", k, re.I)):
            raise ValueError(f"Invalid/duplicate label_id: {k}")
        names.add(k.casefold())
        if (
            label.get("kind", "math") not in ("math", "text")
            or not label["source"]
            or (label.get("kind", "math") == "math" and not label["script"])
        ):
            raise ValueError(f"표기 원문/수식 확인 필요: {k}")
        if label.get("anchor", "center") not in (
            "center",
            "north",
            "south",
            "east",
            "west",
            "north west",
            "north east",
            "south west",
            "south east",
        ):
            raise ValueError(f"Unknown anchor: {k}")
        if "at_point" not in label and "at" not in label:
            raise ValueError(f"표기 {k}의 at 또는 at_point가 필요합니다.")
        _coordinate_pair(label_position(label, points), "at", k)
        _coordinate_pair(label.get("shift_bp", [0, 0]), "shift_bp", k)
        if "size_pt" in label and (not math.isfinite(label["size_pt"]) or label["size_pt"] <= 0):
            raise ValueError(f"수식의 인쇄 크기를 확인하세요: {k}")
        if "source_roi" in label:
            box = pdf.Rect(label["source_roi"])
            if box.is_empty or not pdf.Rect(0, 0, 1, 1).contains(box):
                raise ValueError(f"원본 표기 측정 범위를 확인하세요: {k}")
        if label.get("ink", "black") not in ("black", "white") or not math.isfinite(label.get("rotation_deg", 0)):
            raise ValueError(f"표기 색 또는 회전 각도를 확인하세요: {k}")


def drawing_view_box(plan):
    left, top, right, bottom = plan.get("view_box", (0, 0, *plan["canvas"]))
    if not all(math.isfinite(value) for value in (left, top, right, bottom)) or (
        left >= right or top >= bottom
    ):
        raise ValueError("인쇄 범위 view_box의 좌표를 확인하세요.")
    return left, top, right, bottom


def validate_geometry(source, *, allow_empty=False):
    body = re.sub(r"(?<!\\)%[^\n]*", "", source)
    if not body.strip() and not allow_empty:
        raise ValueError("도형용 TikZ 작도가 비어 있습니다.")
    restricted = {"input", "include", "includegraphics", "openin", "openout", "read", "write",
                  "immediate", "special", "catcode", "csname", "usepackage", "documentclass",
                  "directlua", "scantokens", "endinput", "usepgflibrary", "usetikzlibrary",
                  "pgfplotstableread", "IfFileExists", "InputIfFileExists"}
    if "^^" in body or any(cmd in restricted for cmd in re.findall(r"\\([A-Za-z@]+)", body)):
        raise ValueError("geometry.tikz에는 로컬 도형만 작성하세요. 파일 입출력·외부 명령은 허용하지 않습니다.")


def compose(folder, plan, width, height, style, labels, compiler, *, target_ink=None, probe_cache=None):
    geometry = (folder / "geometry.tikz").read_text(encoding="utf-8-sig")
    validate_geometry(geometry, allow_empty=bool(labels))
    with TemporaryDirectory(dir=folder) as temp:
        build = Path(temp)
        (build / "geometry.tikz").write_text(geometry, encoding="utf-8")
        if labels:
            (build / "labels").mkdir()
        for label in labels:
            lid = label["label_id"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", lid):
                raise ValueError(f"표기 ID를 확인하세요: {lid}")
            name = lid + ".pdf"
            shutil.copyfile(folder / "labels" / name, build / "labels" / name)
        pixels = _fit_and_compose(build, plan, width, height, style, labels, compiler, target_ink, probe_cache)
        for name in ("figure.tex", "figure.pdf", "insert.png"):
            (build / name).replace(folder / name)
        return pixels


def _label_bounds(label, unit, dx, dy):
    x, y = label["at"]
    sx, sy = label.get("shift_bp", (0, 0))
    px, py = dx + x * unit + sx, dy + y * unit - sy
    width, height = label["width_bp"], label["height_bp"]
    if angle := label.get("rotation_deg"):
        a = math.radians(angle)
        c, s = abs(math.cos(a)), abs(math.sin(a))
        width, height = width * c + height * s, width * s + height * c
    anchor = label.get("anchor", "center")
    left = px - (width if "east" in anchor else 0 if "west" in anchor else width / 2)
    top = py - (height if "south" in anchor else 0 if "north" in anchor else height / 2)
    return pdf.Rect(left, top, left + width, top + height)


def _ink_slopes(box, unit, dx, dy, labels, padding):
    # A label at a printed edge moves with its anchor. Its glyph width, height and
    # shift in bp stay fixed. For an exposed geometry edge, use its canvas coordinate.
    coords = [(box.x0 - dx) / unit, (box.y0 - dy) / unit,
              (box.x1 - dx) / unit, (box.y1 - dy) / unit]
    bounds = [(_label_bounds(label, unit, dx, dy), label["at"]) for label in labels if label.get("ink") != "white"]
    for i, edge in enumerate(box):
        offsets = [(abs(rect[i] - edge), at[i % 2]) for rect, at in bounds]
        if offsets:
            distance, anchor = min(offsets)
            if distance <= 2 * padding + 0.24:
                coords[i] = anchor
    return coords[2] - coords[0], coords[3] - coords[1]


def _fit_and_compose(folder, plan, width, height, style, labels, compiler, target_ink, probe_cache):
    points = resolve_points(plan.get("points", {}))
    for label in labels:
        if "at_point" in label:
            label["at"] = list(label_position(label, points))
    left, top, right, bottom = drawing_view_box(plan)
    w, h = right - left, bottom - top
    margin = style["margin_bp"]
    unit = min((width - 2 * margin) / w, (height - 2 * margin) / h)
    if unit <= 0:
        raise ValueError("그림 폭에 비해 여백이 너무 큽니다.")
    dx = (width - w * unit) / 2 - left * unit
    dy = (height - h * unit) / 2 - top * unit
    if target_ink is not None:
        # Probe beyond the frame so that ink cut off by a trial placement cannot look like a fit.
        pad = max(18, 0.25 * max(width, height))
        wtol, htol = WIDTH_TOL_MM / MM_PER_BP, HEIGHT_TOL_MM / MM_PER_BP
        # One cache per prepared figure. Geometry, physical label sizes, frame and padding
        # are fixed across the native feedback trials; only the desired ink box moves.
        probes = {} if probe_cache is None else probe_cache
        if probes:
            unit = min(probes, key=lambda u: max(abs(probes[u].width - target_ink.width) / wtol,
                                                  abs(probes[u].height - target_ink.height) / htol))
        samples = []
        for _ in range(6):
            px = (width - (left + right) * unit) / 2 + pad
            py = (height - (top + bottom) * unit) / 2 + pad
            measured = probes.get(unit)
            if measured is None:
                measured = _compose_at(folder, width + 2 * pad, height + 2 * pad, style, labels,
                                       compiler, unit, px, py, points, probe=True)
            if min(measured.x0, measured.y0, width + 2 * pad - measured.x1,
                   height + 2 * pad - measured.y1) < 0.2:
                raise ValueError("측정용 인쇄 범위를 벗어났습니다. 작도안의 view_box를 확인하세요.")
            probes[unit] = measured
            dw, dh = target_ink.width - measured.width, target_ink.height - measured.height
            score = max(abs(dw) / wtol, abs(dh) / htol)
            samples.append((score, unit, px, py, measured))
            if abs(dw) <= 0.12 and abs(dh) < htol - 0.12:
                break
            # Learn how the ink grows with coordinate scale. Glyphs, strokes and shifts stay fixed.
            prev = min((u for u in probes if not math.isclose(u, unit, rel_tol=1e-8)),
                       key=lambda u: abs(u - unit), default=None)
            if prev is None:
                slopes = _ink_slopes(measured, unit, px, py, labels, style["crop_pad_bp"])
            else:
                prior = probes[prev]
                slopes = [(measured.width - prior.width) / (unit - prev),
                          (measured.height - prior.height) / (unit - prev)]
            intervals = [(delta / slope, tolerance / slope)
                         for delta, slope, tolerance in zip((dw, dh), slopes, (wtol, htol))
                         if slope > 0.01]
            if not intervals:
                break
            step = intervals[0][0]
            if len(intervals) == 2:
                (sw, ew), (sh, eh) = intervals
                # If both dimensions can be met, keep width central and leave raster rounding room.
                low, high = max(sw - ew * .75, sh - eh * .85), min(sw + ew * .75, sh + eh * .85)
                if low <= high:
                    step = min(high, max(low, sw))
            candidate = max(unit * 0.25, min(unit * 4, unit + step))
            if any(abs(sample[1] - candidate) <= unit * 0.0001 for sample in samples):
                if len(samples) == 1 and abs(dh) > htol:
                    candidate = unit * 1.015  # Estimate a width constrained by a fixed-size label.
                else:
                    break
            unit = candidate
        _, unit, px, py, box = min(samples, key=lambda sample: sample[0])
        if box.width > width + 0.12 or box.height > height + 0.12:
            raise ValueError("작도 잉크가 원본 프레임보다 큽니다. 도형의 종횡비와 수식 위치를 확인하세요.")
        x0 = max(0, min(width - box.width, (target_ink.x0 + target_ink.x1 - box.width) / 2))
        y0 = max(0, min(height - box.height, (target_ink.y0 + target_ink.y1 - box.height) / 2))
        dx, dy = px + x0 - box.x0, py + y0 - box.y0
    return _compose_at(folder, width, height, style, labels, compiler, unit, dx, dy, points)


def _compose_at(folder, width, height, style, labels, compiler, unit, dx, dy, points, *, probe=False):
    tex = [
        r"\PassOptionsToPackage{gray}{xcolor}",
        r"\documentclass[tikz,border=0pt]{standalone}",
        r"\usepackage{graphicx}",
        r"\usetikzlibrary{arrows.meta,calc}" if points else r"\usetikzlibrary{arrows.meta}",
        r"\begin{document}",
        r"\begin{tikzpicture}[x=1bp,y=-1bp,line cap=round,line join=round]",
        rf"\path[use as bounding box] (0,0) rectangle ({width:.6f},{height:.6f});",
        r"\begin{pgfinterruptboundingbox}",
        rf"\begin{{scope}}[shift={{({dx:.8f},{dy:.8f})}},x={unit:.8f}bp,y=-{unit:.8f}bp]",
        (
            rf"\tikzset{{curve/.style={{draw=black!{style['curve_black_percent']},line width={style['curve_bp']}bp}},"
            rf"axis/.style={{draw=black!{style['axis_black_percent']},line width={style['axis_bp']}bp,"
            rf"-{{Stealth[length={style['arrow_length_bp']}bp,width={style['arrow_width_bp']}bp]}}}},"
            rf"guide/.style={{draw=black!{style['guide_black_percent']},line width={style['guide_bp']}bp}},"
            rf"dottedguide/.style={{guide,line width={style['dotted_bp']}bp,line cap={style['dash_cap']},"
            rf"dash pattern=on {style['dash_on_bp']}bp off {style['dash_off_bp']}bp}},"
            rf"region/.style={{fill=black!{style['shade_percent']},draw=none}},"
            rf"solidedge/.style={{draw=black,line width={style['solid_edge_bp']}bp}},"
            rf"hiddenedge/.style={{dottedguide,line width={style['hidden_edge_bp']}bp}},"
            rf"sectionedge/.style={{solidedge,line width={style['section_edge_bp']}bp}},"
            rf"sectionfill/.style={{region}},"
            rf"closedpoint/.style={{circle,inner sep=0pt,outer sep=0pt,minimum size={style['point_diameter_bp']}bp,fill=black}},"
            rf"openpoint/.style={{closedpoint,fill=white,draw=black,line width={style['axis_bp']}bp,"
            rf"minimum size={max(0, style['point_diameter_bp'] - style['axis_bp'])}bp}}}}"
        ),
        *(rf"\coordinate ({name}) at ({x:.9f},{y:.9f});" for name, (x, y) in points.items()),
        r"\input{geometry.tikz}",
    ]
    placements = []
    for label in labels:
        x, y = label["at"]
        sx, sy = label.get("shift_bp", (0, 0))  # physical right/up, independent of local drawing axes
        anchor = label.get("anchor", "center")
        graphic = rf"\includegraphics{{labels/{label['label_id']}.pdf}}"
        angle = label.get("rotation_deg", 0)
        if angle:
            graphic = rf"\rotatebox[origin=c]{{{angle:.6f}}}{{{graphic}}}"
        tex.append(
            rf"\node[anchor={anchor},inner sep=0pt,outer sep=0pt,xshift={sx}bp,yshift={sy}bp] at ({x:.7f},{y:.7f}) {{{graphic}}};"
        )
        rect = _label_bounds(label, unit, dx, dy)
        label["placed_box_bp"] = list(rect)
        if probe:
            continue
        allowance = style["crop_pad_bp"] + 0.08
        if rect.x0 < -allowance or rect.y0 < -allowance or rect.x1 > width + allowance or rect.y1 > height + allowance:
            raise ValueError(f"그림 밖 표기 {label['label_id']}: {list(rect)}")
        for old_id, old in placements:
            overlap = old & rect
            if (
                not overlap.is_empty
                and min(overlap.width, overlap.height) > 2 * style["crop_pad_bp"] + 0.1
            ):
                raise ValueError(f"표기 영역 겹침 {old_id}, {label['label_id']}")
        placements.append((label["label_id"], rect))
    tex.extend(
        [r"\end{scope}", r"\end{pgfinterruptboundingbox}", r"\end{tikzpicture}", r"\end{document}"]
    )
    (folder / "figure.tex").write_text("\n".join(tex) + "\n", encoding="utf-8")
    env = os.environ.copy()
    local_cache = ROOT.parent / ".runtime" / "tectonic-cache"
    if local_cache.is_dir():
        env.setdefault("TECTONIC_CACHE_DIR", str(local_cache))
    result = subprocess.run(
        [compiler, "--untrusted", "--reruns", "0", "figure.tex"], cwd=folder, env=env, capture_output=True, timeout=150, check=False,
        creationflags=NO_WINDOW,
    )
    if result.returncode:
        raise ValueError("TikZ: " + result.stderr.decode(errors="replace")[-1400:])
    vector = folder / "figure.pdf"
    with pdf.open(vector) as d:
        # Included label PDFs and raw PDF drawing commands can bypass the TeX color model.
        d.recolor(components=1)
        p = d[0]
        if (
            len(d) != 1
            or abs(p.rect.width - width) > 0.04
            or abs(p.rect.height - height) > 0.04
            or p.get_image_info()
        ):
            raise ValueError("벡터 PDF 규격 또는 벡터 합성 확인 필요")
        if probe:
            return ink_box(p)
        pix = p.get_pixmap(dpi=int(style["dpi"]), colorspace=pdf.csGRAY, alpha=False)
        gray_pdf = d.tobytes(garbage=4, deflate=True)
    vector.write_bytes(gray_pdf)
    pix.save(folder / "insert.png")
    return list(pix.irect)[2:]


def comparison(original, new, out):
    with Image.open(original) as a, Image.open(new) as b:
        ratio = min(2, 660 / a.width, 520 / a.height)
        size = tuple(round(x * ratio) for x in a.size)
        pair = Image.new("RGB", (size[0] * 2 + 24, size[1] + 28), "white")
        pair.paste(a.convert("RGB").resize(size, Image.Resampling.LANCZOS), (0, 24))
        pair.paste(b.convert("RGB").resize(size, Image.Resampling.LANCZOS), (size[0] + 24, 24))
        draw = ImageDraw.Draw(pair)
        draw.text((4, 4), "Original", fill="#333333")
        draw.text((size[0] + 28, 4), "Redrawn", fill="#333333")
        draw.line((size[0] + 12, 24, size[0] + 12, pair.height), fill="#dddddd")
        pair.save(out)
