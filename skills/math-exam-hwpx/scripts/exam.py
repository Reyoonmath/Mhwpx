"""Render source pages, build an editable exam, and independently inspect the saved package."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf as pdf
from lxml import etree as E
from PIL import Image

from figureprep.drawing import render_drawing
from figureprep.hwp_worker import NO_WINDOW, native_export
from figureprep.render import drawing_view_box, program, validate_drawing
from figureprep.style import EXAM, font_info, style_config
from model import content_strings, load_exam

HERE=Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def record(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")


def render_pages(path, folder):
    folder.mkdir(parents=True,exist_ok=False)
    with pdf.open(path) as doc:
        if doc.needs_pass:raise ValueError("A readable, unlocked PDF is required")
        pages=[]
        for i,page in enumerate(doc,1):
            # A phone photo may itself be declared thousands of points wide.
            scale=min(2.5,2200/max(page.rect.width,page.rect.height))
            page.get_pixmap(matrix=pdf.Matrix(scale,scale),alpha=False).save(folder/f"page-{i:03}.png")
            text=page.get_text(sort=True)
            (folder/f"page-{i:03}.txt").write_text(text,encoding="utf8")
            pages.append({"page":i,"text_chars":len(text.strip()),"box":list(page.rect)})
    result={"sha256":digest(path),"pages":pages}
    record(folder/"pages.json",result)
    return result


def measure(exam,work):
    scripts=list(dict.fromkeys(s for text in content_strings(exam) for s in re.findall(r"\$([^$]+)\$",text)))
    root=E.Element("equations")
    if scripts:
        spec=work/"equation-input.json"
        record(spec,{"samples":[{"id":f"EQ{i:04}","script":s} for i,s in enumerate(scripts)]})
        result=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",
                        str(HERE/"equations.ps1"),"-Spec",str(spec),"-OutputStem",str(work/"probe")],
                       capture_output=True,creationflags=NO_WINDOW)
        if result.returncode:
            raise RuntimeError("Hancom equation measurement failed: "+result.stderr.decode(errors="replace")[-2500:])
        with ZipFile(work/"probe.hwpx") as z:
            samples=E.fromstring(z.read("Contents/section0.xml")).findall(".//{*}equation")
        if [eq.findtext("{*}script") for eq in samples]!=scripts:
            raise ValueError("Hancom equation round-trip differs from the manuscript. Check equation syntax.")
        root.extend(samples)
    (work/"equations.xml").write_bytes(E.tostring(root,encoding="utf8"))


def draw(exam,manuscript,work):
    store=work/"drawings";store.mkdir()
    results=[]
    for key,item in exam.get("figures",{}).items():
        src=manuscript.parent/"figures"/key
        plan=json.loads((src/"plan.json").read_text(encoding="utf-8-sig"))
        width=item["width_mm"]*72/25.4
        style=style_config(None,item["width_mm"],EXAM)
        fonts={k:font_info(style[k]) for k in ("math_font","korean_font")}
        validate_drawing(plan)
        l,t,r,b=drawing_view_box(plan)
        margin=style["margin_bp"] if "view_box" in plan else 0
        height=(width-2*margin)*(b-t)/(r-l)+2*margin
        folder=store/key;folder.mkdir()
        render_drawing(folder,src,plan,width,height,style,fonts,program("tectonic"))
        file=store/f"q{key}.png"
        file.write_bytes((folder/"insert.png").read_bytes())
        results.append({"number":key,"file":file.name,"width_mm":item["width_mm"],"height_mm":height*25.4/72,"sha256":digest(file)})
    record(work/"drawings.json",results)


def contents(path):
    with ZipFile(path) as z:
        if z.testzip():raise ValueError("Damaged HWPX")
        manifest=E.fromstring(z.read("Contents/content.hpf"))
        parts={v.get("id"):v.get("href") for v in manifest.findall(".//{*}item")}
        sections=[E.fromstring(z.read(parts[v.get("idref")])) for v in manifest.findall(".//{*}itemref") if re.fullmatch(r"Contents/section\d+\.xml",parts[v.get("idref")])]
        text=[];equations=[];images=[]
        for section in sections:
            text.append("".join("".join(t.itertext()) for t in section.findall(".//{*}t")))
            equations.extend(eq.text for eq in section.findall(".//{*}script"))
            for pic in section.findall(".//{*}pic"):
                blob=z.read(parts[pic.find("{*}img").get("binaryItemIDRef")])
                with Image.open(BytesIO(blob)) as im:
                    gray=im.convert("RGB")
                    images.append((im.size,hashlib.sha256(gray.tobytes()).hexdigest()))
    return ["".join(t.split()) for t in text],equations,images


def build(args):
    manuscript=args.manuscript.resolve()
    exam=load_exam(manuscript)
    if exam.get("source_sha256")!=digest(args.pdf):raise ValueError("source_sha256 does not match the input PDF")
    work=args.out.resolve();work.mkdir(parents=True,exist_ok=False)
    draw(exam,manuscript,work);measure(exam,work)
    subprocess.run([sys.executable,"-B",str(HERE/"compose.py"),str(manuscript),str(work)],check=True)
    candidate=work/"candidate.hwpx";saved=work/"exam.hwpx";printed=work/"print.pdf"
    native_record=native_export([(candidate,printed,saved)])[0]
    if native_record["status"]!="exported":raise RuntimeError(native_record)
    before=contents(candidate);after=contents(saved)
    if before!=after:raise ValueError("Section text, equation scripts or ordered figure pixels changed in Hancom")
    # Check that the compiler emitted the actual manuscript equations, including repeats.
    from collections import Counter
    expected=Counter(s for t in content_strings(exam) for s in re.findall(r"\$([^$]+)\$",t))
    if Counter(after[1])!=expected:raise ValueError("Missing or extra manuscript equation")
    review=render_pages(printed,work/"review")
    if len(review["pages"])!=len(exam["pages"]):raise ValueError("Page overflow. Revise the manuscript page plan and rebuild in a new directory.")
    if len(after[2])!=sum(k=="fig" for q in exam["questions"] for k,_ in q["blocks"]):
        raise ValueError("Placed figure count differs from manuscript")
    record(work/"checks.json",{"reopened":True,"native":native_record,"source_sha256":digest(args.pdf),
           "manuscript_sha256":digest(manuscript),"hwpx_sha256":digest(saved),"pdf_sha256":digest(printed),
           "pages":len(review["pages"]),"questions":len(exam["questions"]),"equations":len(after[1]),"figures":len(after[2]),"visual_review":"pending"})
    print(saved)


def main():
    parser=argparse.ArgumentParser(description=__doc__);subs=parser.add_subparsers(dest="action",required=True)
    for cmd in ["inspect","build"]:
        sub=subs.add_parser(cmd);sub.add_argument("pdf",type=Path);sub.add_argument("--out",type=Path,required=True)
        if cmd=="build":sub.add_argument("manuscript",type=Path)
    args=parser.parse_args()
    if args.action=="inspect":print(render_pages(args.pdf,args.out)["sha256"])
    else:build(args)


if __name__=="__main__":main()
