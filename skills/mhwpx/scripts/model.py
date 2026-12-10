"""Validate the transcription before opening Hancom or invoking TeX."""
import json
import math
import re
from pathlib import Path


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def load_exam(path: Path):
    exam = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(exam.get("title"), str) or not exam["title"].strip():
        raise ValueError("title must contain the exam title")
    questions = exam["questions"]
    identifiers = [q["id"] for q in questions]
    if not identifiers or not all(isinstance(i, str) and i for i in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ValueError("Provide unique string identifiers for all questions")
    pages = exam["pages"]
    if not pages or any(not isinstance(cols,list) or len(cols) not in (1,2)
                        or not all(isinstance(c,list) for c in cols) or not cols[0] for cols in pages):
        raise ValueError("Each page needs one or two columns and a nonempty first column")
    if [i for cols in pages for col in cols for i in col] != identifiers:
        raise ValueError("The page plan must cover each question once in reading order")
    if "page_headers" in exam:
        headers=exam["page_headers"]
        if not isinstance(headers,list) or len(headers)!=len(pages) or any(
            h is not None and (not isinstance(h,dict) or not isinstance(h.get("title"),str)
                               or not isinstance(h.get("subtitle",""),str)) for h in headers):
            raise ValueError("page_headers must contain one title/subtitle object or null per page")
    figures = exam.get("figures", {})
    used = set()
    for identifier, fig in figures.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",identifier):
            raise ValueError(f"Invalid figure ID {identifier!r}")
        if not 0 < fig["width_mm"] <= 230:
            raise ValueError(f"Invalid print width for {identifier}")
    for q in questions:
        if not isinstance(q["label"],str) or not q["label"].strip() or not q["blocks"] or q["blocks"][0][0]!="q":
            raise ValueError(f"{q['id']} needs its printed label and a first q block")
        gap=q.get("before_pt",0)
        if not math.isfinite(gap) or gap<0 or q.get("choice_rows","auto") not in ("auto","one","three","five"):
            raise ValueError(f"Invalid layout of {q['id']}")
        for i,(kind,value) in enumerate(q["blocks"]):
            if kind=="fig":
                if value not in figures: raise ValueError(f"Missing figure {value}")
                used.add(value)
            elif kind in ("q","p","display"):
                if not isinstance(value,str) or (kind=="q" and i): raise ValueError(f"Invalid {kind} block")
            elif kind in ("box","view","choices","long"):
                if not isinstance(value,list) or not value or not all(isinstance(v,str) for v in value):
                    raise ValueError(f"Invalid {kind} contents")
                if kind in ("choices","long") and len(value)>10:raise ValueError("Use paragraphs for lists over ten entries")
            elif kind=="table":
                if not isinstance(value,list) or not value or not all(isinstance(row,list) and row and len(row)==len(value[0]) and all(isinstance(v,str) for v in row) for row in value):
                    raise ValueError("Tables require a rectangular grid of strings")
            else:raise ValueError(f"Unknown block {kind}")
    if used!=set(figures): raise ValueError("Unplaced figure definitions")
    for key in ("front","closing"):
        if not isinstance(exam.get(key,[]),list) or not all(isinstance(v,str) for v in exam.get(key,[])):
            raise ValueError(f"{key} must be a list of paragraphs")
    for s in content_strings(exam):
        if s.count("$")%2 or "$$" in s:raise ValueError(f"Invalid equation delimiters in {s!r}")
    return exam


def content_strings(exam):
    if "page_headers" in exam:
        for h in exam["page_headers"]:
            if h:yield from (h["title"], h.get("subtitle",""))
    else:
        yield from (exam["title"],exam.get("subtitle",""))
    for key in ("front","closing"):
        yield from strings(exam.get(key,[]))
    for _ in exam["pages"]:
        yield from (exam.get("school",""),exam.get("subject",""))
    for q in exam["questions"]:
        for kind,value in q["blocks"]:
            if kind!="fig":yield from strings(value)
