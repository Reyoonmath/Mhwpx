"""Print styles and verification of the registered Windows TrueType fonts."""

import json
import math
import os
import re
from pathlib import Path

from fontTools.ttLib import TTFont

from .package import digest

ROOT = Path(__file__).resolve().parent
DEFAULT = ROOT / "resources" / "style.json"
EXAM = "exam-10y"


def plan_profile(plan, *, standalone=False):
    profile = plan.get("style_profile", EXAM if standalone else None)
    if profile not in (None, EXAM):
        raise ValueError(f"알 수 없는 작도 기준: {profile}")
    return profile


def style_config(path=None, width_mm=None, profile=None):
    data = json.loads(DEFAULT.read_text(encoding="utf-8"))
    if profile is not None:
        if profile != EXAM:
            raise ValueError(f"알 수 없는 작도 기준: {profile}")
        data.update(json.loads((DEFAULT.parent / "exam-10y.json").read_text(encoding="utf-8")))
    if path:
        supplied = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        unknown = set(supplied) - data.keys()
        if unknown:
            raise ValueError(f"Unknown style fields: {sorted(unknown)}")
        data.update(supplied)
        if "label_pt" in supplied and "graph_formula_pt" not in supplied:
            data["graph_formula_pt"] = data["label_pt"]
    if width_mm is not None:
        data["width_mm"] = width_mm
    if data["dotted_bp"] is None:
        data["dotted_bp"] = data["guide_bp"]
    for key in (
        "label_pt",
        "graph_formula_pt",
        "curve_bp",
        "axis_bp",
        "guide_bp",
        "dotted_bp",
        "dash_on_bp",
        "dash_off_bp",
        "arrow_length_bp",
        "arrow_width_bp",
        "point_diameter_bp",
        "solid_edge_bp",
        "hidden_edge_bp",
        "section_edge_bp",
        "dpi",
        "shade_percent",
        "margin_bp",
        "crop_pad_bp",
        "width_mm",
    ):
        value = data[key]
        if key == "width_mm" and value is None:
            continue
        if (
            not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
            or (not value and key not in ("shade_percent", "margin_bp"))
        ):
            raise ValueError(f"Invalid style field: {key}")
    if data["shade_percent"] > 100 or data["insertion_format"] != "png" or int(data["dpi"]) != data["dpi"]:
        raise ValueError("Expected PNG, integer dpi, shading between 0 and 100")
    if data["dash_cap"] not in ("butt", "round"):
        raise ValueError("dash_cap must be butt or round")
    for key in ("curve_black_percent", "axis_black_percent", "guide_black_percent"):
        if not isinstance(data[key], (int, float)) or not 0 <= data[key] <= 100:
            raise ValueError(f"Invalid style field: {key}")
    for k in ("math_font", "korean_font"):
        f = Path(os.path.expandvars(data[k]))
        if not f.is_absolute():
            beside = (Path(path).resolve().parent if path else DEFAULT.parent) / f
            f = beside if beside.is_file() else Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / f
        if not f.is_file():
            raise FileNotFoundError(f)
        data[k] = str(f.resolve())
    return data


def font_info(path):
    with TTFont(path) as f:
        if "glyf" not in f:
            raise ValueError(f"한글 표기에는 TrueType 윤곽(glyf)을 담은 글꼴이 필요합니다: {path}")
        info = {
            "file": Path(path).name,
            "sha256": digest(Path(path).read_bytes()),
            "family": f["name"].getBestFamilyName(),
            "korean_family": next(
                (n.toUnicode() for n in f["name"].names if n.nameID == 1 and n.langID == 0x412),
                f["name"].getBestFamilyName(),
            ),
            "postscript": f["name"].getDebugName(6),
            "version": f["name"].getDebugName(5),
        }
    import winreg

    for hive, root in (
        (winreg.HKEY_LOCAL_MACHINE, Path(os.environ["WINDIR"]) / "Fonts"),
        (winreg.HKEY_CURRENT_USER, Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts"),
    ):
        try:
            key = winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except FileNotFoundError:
            continue
        with key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, i)
                if not isinstance(value, str):
                    continue
                installed = root / value
                matches_name = (
                    Path(value).name.lower() == Path(path).name.lower()
                    or info["family"].lower() in name.lower()
                )
                if matches_name and installed.is_file() and digest(installed.read_bytes()) == info["sha256"]:
                    info["windows_registration"] = {
                        "name": name,
                        "file": installed.name,
                        "sha256_verified": True,
                    }
                    return info
    raise ValueError(f"동일한 파일의 Windows 글꼴 등록을 확인할 수 없습니다: {path}")


def label_size(label, style):
    if "size_pt" in label:
        return label["size_pt"]
    # Older graph plans identify a function by its printed equation alone.
    function_equation = re.match(r"^\s*(?:[xy]|[fgh]\s*\([^)]*\))\s*=", label.get("script") or "")
    if label.get("kind", "math") == "math" and (
        label.get("role") == "graph_formula" or ("role" not in label and function_equation)
    ):
        return style["graph_formula_pt"]
    return style["label_pt"]
