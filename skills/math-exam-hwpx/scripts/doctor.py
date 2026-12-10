"""Check the installed interpreter, native automation registration and drawing tools."""
import os
import sys
import winreg
from pathlib import Path
from figureprep.render import program
from figureprep.style import EXAM, font_info, style_config

def registered(hive, key, name):
    for view in [winreg.KEY_WOW64_32KEY,winreg.KEY_WOW64_64KEY]:
        try:
            with winreg.OpenKey(hive,key,0,winreg.KEY_READ|view) as entry:
                yield winreg.QueryValueEx(entry,name)[0]
        except OSError:
            continue

def check():
    print("Python:",sys.version.split()[0])
    if not any(registered(winreg.HKEY_CLASSES_ROOT,r"HWPFrame.HwpObject\CLSID","")):
        raise RuntimeError("Hancom HwpObject COM registration missing")
    module=os.environ.get("FIGUREPREP_HWP_MODULE","FilePathCheckerModuleExample")
    if not any(Path(f).is_file() for f in registered(winreg.HKEY_CURRENT_USER,r"Software\HNC\HwpAutomation\Modules",module)):
        raise RuntimeError(f"Hancom file access module missing: {module}")
    print("Hancom COM registration and module found. Build verifies the actual worker.")
    try:
        print("Tectonic:",program("tectonic"))
        style=style_config(profile=EXAM)
        for key in ("math_font","korean_font"):print(key,font_info(style[key])["family"])
    except (OSError,ValueError) as exc:
        print("Drawing prerequisites incomplete:",exc)
        return 2
    return 0

if __name__=="__main__":sys.exit(check())
