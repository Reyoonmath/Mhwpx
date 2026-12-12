"""Compare manuscript order, table structure and editable objects across the native save."""

import hashlib
import re
import unicodedata
from io import BytesIO
from itertools import zip_longest
from zipfile import ZipFile

from lxml import etree as E
from model import page_items
from PIL import Image


def pixels(data):
    with Image.open(BytesIO(data)) as image:
        return image.size, hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()


def section_tokens(section, read_image):
    """Retain paragraph and cell boundaries but allow Hancom to merge adjacent runs."""
    tokens = []

    def prose(text):
        if not text:
            return
        if tokens and tokens[-1][0] == "text":
            text = tokens.pop()[1] + text
        tokens.append(("text", text))

    def visit(node):
        name = E.QName(node).localname
        if name in ("linesegarray", "shapeComment", "secPr"):
            return
        if name == "t":
            prose(node.text)
            for child in node:
                tag = E.QName(child).localname
                if tag in ("lineBreak", "tab"):
                    tokens.append((tag, ""))
                else:
                    visit(child)
                prose(child.tail)
            return
        if name == "equation":
            script = node.findtext("{*}script")
            if not script:
                raise ValueError("Empty Hancom equation")
            tokens.append(("eq", script))
            return
        if name == "pic":
            image = node.find("{*}img")
            tokens.append(("fig", read_image(image.get("binaryItemIDRef"))))
            return
        group = name in ("p", "tbl", "tr", "tc", "header", "footer")
        if group:
            details = ()
            if name == "p":
                details = (node.get("columnBreak", "0"), node.get("pageBreak", "0"))
            if name == "tbl":
                details = (node.get("rowCnt"), node.get("colCnt"))
            if name == "tc":
                addr, span = node.find("{*}cellAddr"), node.find("{*}cellSpan")
                details = (
                    addr.get("rowAddr"),
                    addr.get("colAddr"),
                    span.get("rowSpan"),
                    span.get("colSpan"),
                )
            tokens.append((name, details))
        for child in node:
            visit(child)
        if group:
            tokens.append(("end", name))

    visit(section)
    return [
        (kind, unicodedata.normalize("NFC", " ".join(v.split())) if kind == "text" else v)
        for kind, v in tokens
        if kind != "text" or v.strip()
    ]


def contents(path):
    with ZipFile(path) as z:
        if z.testzip() or len(z.namelist()) != len(set(z.namelist())):
            raise ValueError(f"Damaged or duplicate HWPX entries in {path.name}")
        manifest = E.fromstring(z.read("Contents/content.hpf"))
        items = manifest.findall(".//{*}item")
        parts = {v.get("id"): v.get("href") for v in items}
        if len(items) != len(parts):
            raise ValueError("Duplicate manifest ID")
        spine = [parts[v.get("idref")] for v in manifest.findall(".//{*}itemref")]
        sections = [s for s in spine if re.fullmatch(r"Contents/section\d+\.xml", s)]
        if not sections or len(set(sections)) != len(sections):
            raise ValueError("Missing or duplicate HWPX sections")
        return [
            section_tokens(E.fromstring(z.read(s)), lambda key: pixels(z.read(parts[key])))
            for s in sections
        ]


def manuscript_tokens(exam, page, drawings):
    for kind, value in page_items(exam, page):
        if kind == "fig":
            yield "fig", drawings[value]
        elif kind == "label":
            yield "text", value
        else:
            for i, part in enumerate(value.split("$")):
                if i % 2:
                    yield "eq", part
                else:
                    yield "text", re.sub(r"【([가나다])】", r"(\1)", part)


def sequence(tokens):
    """Ignore generated spacing when matching plain text to the unformatted manuscript."""
    for kind, value in tokens:
        if kind == "text":
            for char in unicodedata.normalize("NFC", value):
                if not char.isspace():
                    yield kind, char
        elif kind in ("eq", "fig"):
            yield kind, value


def compare(left, right, stage, page):
    for index, (a, b) in enumerate(zip_longest(left, right), 1):
        if a != b:
            raise ValueError(
                f"{stage} mismatch on page {page}, item {index}: {str(a)[:110]} -> {str(b)[:110]}"
            )


def check_document(exam, work):
    before = contents(work / "candidate.hwpx")
    after = contents(work / "exam.hwpx")
    if len(before) != len(after) or len(after) != len(exam["pages"]):
        raise ValueError("Section count differs from the manuscript page plan")
    drawings = {k: pixels((work / "drawings" / f"q{k}.png").read_bytes()) for k in exam.get("figures", {})}
    for page, (draft, saved) in enumerate(zip(before, after, strict=True), 1):
        expected = manuscript_tokens(exam, page, drawings)
        compare(sequence(expected), sequence(draft), "Manuscript", page)
        compare(draft, saved, "Hancom round-trip", page)
    return {
        field: sum(k == tag for section in after for k, _ in section)
        for tag, field in [("eq", "equations"), ("fig", "figures"), ("tbl", "tables")]
    }
