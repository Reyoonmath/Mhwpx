"""HWPX package I/O and verification primitives."""

import json
import math
import posixpath
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from PIL import Image

NS = {
    k: "http://www.hancom.co.kr/hwpml/2011/" + v
    for k, v in {"hp": "paragraph", "hc": "core", "hh": "head", "hs": "section"}.items()
}
NS["opf"] = "http://www.idpf.org/2007/opf/"
HPF = "Contents/content.hpf"


def tag(prefix, local):
    return f"{{{NS[prefix]}}}{local}"


def element(node, local):
    return node.find("hp:" + local, NS)


def xml(data):
    return ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))


def serialize(node):
    return ET.tostring(node, xml_declaration=True, encoding="UTF-8", standalone=True)


def digest(data):
    return sha256(data).hexdigest()


def grayscale_png(path):
    """Also normalize existing PNG assets supplied directly to the package writer."""
    data = path.read_bytes()
    with Image.open(BytesIO(data)) as im:
        if im.format == "PNG" and im.mode in ("1", "L", "LA", "I;16"):
            return data
        gray = im.convert("RGBA").convert("LA") if im.has_transparency_data else im.convert("L")
        gray.info.clear()
        output = BytesIO()
        gray.save(output, format="PNG", dpi=im.info.get("dpi"))
        return output.getvalue()


@contextmanager
def staged_output(path):
    with NamedTemporaryFile(dir=Path(path).parent, delete=False, suffix=".tmp") as stream:
        pending = Path(stream.name)
    try:
        yield pending
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def write_json(path, data):
    with staged_output(path) as pending, pending.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def package_write(source, target, changes, removed=()):
    if Path(source).resolve() == Path(target).resolve():
        raise ValueError("Input and output must differ")
    with staged_output(target) as pending, ZipFile(source) as old, ZipFile(pending, "w") as new:
        names = set(old.namelist())
        for entry in old.infolist():
            if entry.filename not in removed:
                data = changes[entry.filename] if entry.filename in changes else old.read(entry)
                new.writestr(entry, data)
        for name, data in changes.items():
            if name not in names:
                new.writestr(name, data, compress_type=ZIP_DEFLATED)
        new.comment = old.comment


def local_path(names, href):
    if not href:
        return None
    href = href.replace("\\", "/")
    for value in (href, unquote(href)):
        for candidate in (value.lstrip("/"), posixpath.normpath(posixpath.join("Contents", value))):
            if candidate in names:
                return candidate
    return None


def width_changed(before, after):
    # Decimal HWP widths land on either side of the cutoff when represented as floats.
    return abs(after - before) > 0.007 + max(math.ulp(before), math.ulp(after))


def media_references(root, member, names):
    """Collect binary identifiers and package paths in the owning XML part."""
    ids, paths = set(), set()
    for node in root.iter():
        for attr, value in node.attrib.items():
            key = ET.QName(attr).localname.lower()
            if (
                key
                in {
                    "binaryitemidref",
                    "bindataid",
                    "bindataidref",
                    "binitemidref",
                    "imageidref",
                    "fileidref",
                    "audioidref",
                    "videoidref",
                }
                or key.endswith("bindataidref")
                or (
                    key in {"idref", "fallback", "fallback-style"}
                    and node.tag.startswith("{" + NS["opf"] + "}")
                )
            ):
                ids.add(value)
            elif key in {"href", "src", "path", "target", "full-path"}:
                href = unquote(value.replace("\\", "/").partition("#")[0])
                if href and ":" not in href:
                    base = posixpath.dirname(member)
                    if member.endswith(".rels") and posixpath.basename(base) == "_rels":
                        base = posixpath.dirname(base)
                    for candidate in (href.lstrip("/"), posixpath.join(base, href)):
                        name = posixpath.normpath(candidate)
                        if name in names:
                            paths.add(name)
    return ids, paths
