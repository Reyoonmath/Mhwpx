"""Build native Hancom label documents and verify their embedded TrueType outlines."""

import os
import re
from contextlib import ExitStack
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pymupdf as pdf
from fontTools.ttLib import TTFont
from lxml import etree as ET
from PIL import Image

from .package import NS, element, package_write, serialize, tag, xml
from .style import ROOT

SHELL = ROOT / "resources" / "label-shell.hwpx"


def label_hwpx(labels, path, style, fonts):
    with ZipFile(SHELL) as z:
        sec = xml(z.read("Contents/section0.xml"))
        header = xml(z.read("Contents/header.xml"))
    prototype = sec[0]
    sec.remove(prototype)
    cp = header.xpath(".//hh:charPr[@id='7']", namespaces=NS)[0]
    pool = cp.getparent()
    korean = fonts["korean_font"]
    name = korean.get("korean_family", korean["family"])
    if os.name == "nt" and "korean_family" not in korean:
        with TTFont(style["korean_font"]) as font:
            name = next(
                (n.toUnicode() for n in font["name"].names if n.nameID == 1 and n.langID == 0x412), name
            )
    korean_ref = {}
    for face in header.xpath(".//hh:fontface", namespaces=NS):
        idx = max(int(f.get("id")) for f in face) + 1
        ET.SubElement(face, tag("hh", "font"), id=str(idx), face=name, type="TTF", isEmbedded="0")
        face.set("fontCnt", str(len(face)))
        korean_ref[face.get("lang").lower()] = str(idx)
    for i, label in enumerate(labels):
        par = deepcopy(prototype)
        if i:
            par.remove(par[0])
        par.set("id", str(100 + i))
        par.set("pageBreak", str(int(i > 0)))
        run = par[-1]
        eq = element(run, "equation")
        size = round(label.get("size_pt", style["label_pt"]) * 100)
        if label.get("kind", "math") == "text":
            run.remove(eq)
            c = deepcopy(cp)
            cid = str(max(int(child.get("id")) for child in pool) + 1)
            c.attrib.update({"id": cid, "height": str(size)})
            ref = c.find("hh:fontRef", NS)
            for lang, value in korean_ref.items():
                ref.set(lang, value)
            pool.append(c)
            pool.set("itemCnt", str(len(pool)))
            run.set("charPrIDRef", cid)
            ET.SubElement(run, tag("hp", "t")).text = label["source"]
        else:
            eq.attrib.update(
                {"id": str(1000 + i), "font": fonts["math_font"]["family"], "baseUnit": str(size)}
            )
            if "native_object" in label:
                measured = label["native_object"]
                element(eq, "sz").attrib.update({k: str(v) for k, v in measured["size_hwpunit"].items()})
                eq.set("baseLine", str(measured["baseline_percent"]))
            element(eq, "script").text = label["script"]
        sec.append(par)
    package_write(
        SHELL,
        path,
        {
            "Contents/section0.xml": serialize(sec),
            "Contents/header.xml": serialize(header),
            "Preview/PrvText.txt": "\n".join(label["source"] for label in labels).encode("utf-8"),
        },
    )


def ink_bounds(page, zoom=6):
    pix = page.get_pixmap(matrix=pdf.Matrix(zoom, zoom), colorspace=pdf.csGRAY, alpha=False)
    gray = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    bbox = gray.point(lambda v: 255 if v < 248 else 0).getbbox()
    if not bbox:
        raise ValueError("빈 표기 또는 그림")
    return pdf.Rect(*[c / zoom for c in bbox])


def glyph_outline(font, name):
    if "glyf" not in font:
        raise ValueError("글리프 대조에는 TrueType 윤곽(glyf)이 필요합니다.")
    table = font["glyf"]
    coords, ends, flags = table[name].getCoordinates(table)
    return tuple(coords), tuple(ends), tuple(int(x) & 1 for x in flags)


def white_label(page):
    """Paint white through the opacity of the verified, transparent vector label."""
    doc = page.parent
    x, y = page.rect.width, page.rect.height
    resources = doc.xref_get_key(page.xref, "Resources")[1]
    mask = doc.get_new_xref()
    doc.update_object(
        mask,
        f"<< /Type /XObject /Subtype /Form /BBox [0 0 {x} {y}] "
        f"/Resources {resources} /Group << /S /Transparency /I true /CS /DeviceGray >> >>",
    )
    doc.update_stream(mask, page.read_contents())
    doc.xref_set_key(
        page.xref,
        "Resources",
        f"<< /ExtGState << /Ink << /Type /ExtGState /SMask << /S /Alpha /G {mask} 0 R >> >> >> >>",
    )
    stream = doc.get_new_xref()
    doc.update_object(stream, "<<>>")
    doc.update_stream(stream, f"q /Ink gs 1 g 0 0 {x} {y} re f Q".encode("ascii"))
    page.set_contents(stream)


def crop_label(input_pdf, out, label, style, fonts, native_base):
    role = "korean_font" if label.get("kind") == "text" else "math_font"
    wanted = fonts[role]
    with pdf.open(input_pdf) as d, TTFont(style[role]) as original, ExitStack() as font_stack:
        if len(d) != 1:
            raise ValueError("독립 표기 HWPX가 한 쪽을 넘었습니다.")
        page = d[0]
        if page.get_images():
            raise ValueError("표기 PDF가 비트맵을 포함합니다.")
        cmap = original.getBestCmap()
        spans = page.get_texttrace()
        if not spans:
            raise ValueError("검증할 글리프가 없습니다.")
        embedded = {}

        def normalize(s):
            return re.sub(r"[\s_-]", "", s.split("+")[-1]).lower()

        for xref, ext, _, name, *_ in page.get_fonts():
            if ext != "ttf":
                raise ValueError(f"허용하지 않은 PDF 글꼴 형식 {name} ({ext})")
            embedded[normalize(name)] = font_stack.enter_context(TTFont(BytesIO(d.extract_font(xref)[3])))
        allowed = {normalize(wanted["family"]), normalize(wanted["postscript"])}
        checks = set()
        for span in spans:
            face = normalize(span["font"])
            if face not in allowed or face not in embedded:
                raise ValueError(f"대체 글꼴 {span['font']}")
            f = embedded[face]
            if f["head"].unitsPerEm != original["head"].unitsPerEm:
                raise ValueError("글꼴 단위 불일치")
            for cp, gid, *_ in span["chars"]:
                if not gid or cp not in cmap or cp == 0xFFFD:
                    raise ValueError(f"누락되었거나 매핑되지 않은 글리프 U+{cp:04X}")
                if (cp, gid) not in checks:
                    if glyph_outline(f, f.getGlyphName(gid)) != glyph_outline(original, cmap[cp]):
                        raise ValueError(f"지정한 TTF와 글리프 윤곽 불일치 U+{cp:04X}")
                    checks.add((cp, gid))
        box = ink_bounds(page, 8)
        scale = label.get("size_pt", style["label_pt"]) / native_base
        pad = style["crop_pad_bp"] / scale
        clip = box + (-pad, -pad, pad, pad)
        if not page.rect.contains(clip):
            raise ValueError("표기가 쪽 가장자리에 닿았습니다.")
        # Neither a thumbnail nor a text bounding box: keep all painted operators and actual baselines.
        with pdf.open() as result:
            cropped = result.new_page(width=clip.width * scale, height=clip.height * scale)
            cropped.show_pdf_page(cropped.rect, d, 0, clip=clip)
            if label.get("ink") == "white":
                white_label(cropped)
            pix = cropped.get_pixmap(alpha=True, matrix=pdf.Matrix(3, 3))
            if pix.pixel(0, 0)[-1] > 16:
                raise ValueError("표기 PDF에 불투명한 배경이 남았습니다.")
            result.save(out, garbage=4, deflate=True)
        baselines = sorted({round((ch[2][1] - clip.y0) * scale, 3) for span in spans for ch in span["chars"]})
        return {
            "font_file": wanted["file"],
            "font_sha256": wanted["sha256"],
            "outline_verified": True,
            "native_base_pt": native_base,
            "print_scale": scale,
            "rendered_font_sizes_pt": sorted({round(s["size"] * scale, 3) for s in spans}),
            "glyphs": [f"U+{cp:04X}" for cp, _ in sorted(checks)],
            "crop_box_bp": list(clip),
            "width_bp": clip.width * scale,
            "height_bp": clip.height * scale,
            "baselines_from_top_bp": baselines,
        }
