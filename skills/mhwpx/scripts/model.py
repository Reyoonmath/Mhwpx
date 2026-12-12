"""Validate the transcription before opening Hancom or invoking TeX."""

import json
import math
import re
from pathlib import Path

MARKS = "①②③④⑤⑥⑦⑧⑨⑩"


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def load_exam(path: Path):
    exam = read_json(path)
    if not isinstance(exam, dict) or not isinstance(exam.get("questions"), list):
        raise TypeError("Provide a manuscript object with a questions list")
    for field in ("subtitle", "school", "subject"):
        if not isinstance(exam.get(field, ""), str):
            raise TypeError(f"{field} must be text")
    if not isinstance(exam.get("title"), str) or not exam["title"].strip():
        raise ValueError("title must contain the exam title")
    questions = exam["questions"]
    if any(not isinstance(q, dict) for q in questions):
        raise ValueError("Each question must be an object")
    identifiers = [q.get("id") for q in questions]
    if (
        not identifiers
        or not all(isinstance(i, str) and i.strip() for i in identifiers)
        or len(set(identifiers)) != len(identifiers)
    ):
        raise ValueError("Provide unique string identifiers for all questions")
    pages = exam.get("pages")
    if (
        not isinstance(pages, list)
        or not pages
        or any(
            not isinstance(cols, list)
            or len(cols) not in (1, 2)
            or not all(isinstance(c, list) for c in cols)
            or not cols[0]
            for cols in pages
        )
    ):
        raise ValueError("Each page needs one or two columns and a nonempty first column")
    if [i for cols in pages for col in cols for i in col] != identifiers:
        raise ValueError("The page plan must cover each question once in reading order")
    if "page_headers" in exam:
        headers = exam["page_headers"]
        if (
            not isinstance(headers, list)
            or len(headers) != len(pages)
            or any(
                h is not None
                and (
                    not isinstance(h, dict)
                    or not isinstance(h.get("title"), str)
                    or not isinstance(h.get("subtitle", ""), str)
                )
                for h in headers
            )
        ):
            raise ValueError("page_headers must contain one title/subtitle object or null per page")
    figures = exam.get("figures", {})
    if not isinstance(figures, dict):
        raise TypeError("figures must map IDs to print settings")
    used = set()
    names = set()
    for identifier, fig in figures.items():
        if (
            not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", identifier)
            or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", identifier, re.IGNORECASE)
            or identifier.casefold() in names
        ):
            raise ValueError(f"Invalid or duplicate Windows figure ID {identifier!r}")
        names.add(identifier.casefold())
        if (
            not isinstance(fig, dict)
            or type(fig.get("width_mm")) not in (int, float)
            or not 0 < fig["width_mm"] <= 230
        ):
            raise ValueError(f"Invalid print width for {identifier}")
    for q in questions:
        if (
            not isinstance(q.get("label"), str)
            or not q["label"].strip()
            or "$" in q["label"]
            or not isinstance(q.get("blocks"), list)
            or not q["blocks"]
            or not all(isinstance(b, list) and len(b) == 2 for b in q["blocks"])
            or q["blocks"][0][0] != "q"
        ):
            raise ValueError(f"{q['id']} needs its printed label and a first q block")
        gap = q.get("before_pt", 0)
        if (
            type(gap) not in (int, float)
            or not math.isfinite(gap)
            or gap < 0
            or q.get("choice_rows", "auto") not in ("auto", "one", "three", "five")
        ):
            raise ValueError(f"Invalid layout of {q['id']}")
        for i, (kind, value) in enumerate(q["blocks"]):
            if kind == "fig":
                if not isinstance(value, str) or value not in figures:
                    raise ValueError(f"Missing figure {value}")
                used.add(value)
            elif kind in ("q", "p", "display"):
                if not isinstance(value, str) or (kind == "q" and i):
                    raise ValueError(f"Invalid {kind} block")
            elif kind in ("box", "view", "choices", "long"):
                if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
                    raise ValueError(f"Invalid {kind} contents")
                if kind in ("choices", "long") and len(value) > 10:
                    raise ValueError("Use paragraphs for lists over ten entries")
            elif kind == "table":
                if (
                    not isinstance(value, list)
                    or not value
                    or not all(
                        isinstance(row, list)
                        and row
                        and len(row) == len(value[0])
                        and all(isinstance(v, str) for v in row)
                        for row in value
                    )
                ):
                    raise ValueError("Tables require a rectangular grid of strings")
            else:
                raise ValueError(f"Unknown block {kind}")
    if used != set(figures):
        raise ValueError("Unplaced figure definitions")
    for key in ("front", "closing"):
        if not isinstance(exam.get(key, []), list) or not all(
            isinstance(v, str) for v in exam.get(key, [])
        ):
            raise ValueError(f"{key} must be a list of paragraphs")
    for s in content_strings(exam):
        if s.count("$") % 2 or "$$" in s or any(not v.strip() for v in s.split("$")[1::2]):
            raise ValueError(f"Invalid equation delimiters in {s!r}")
    return exam


def page_items(exam, page):
    """Expected manuscript in section order, including numbers added by the compositor."""
    if "page_headers" in exam:
        header = exam["page_headers"][page - 1]
    else:
        header = exam if page == 1 else None
    if header:
        yield "text", header["title"]
        yield "text", header.get("subtitle", "")
    yield "text", exam.get("school", "")
    yield "text", f"{page} / {len(exam['pages'])}"
    yield "text", exam.get("subject", "")
    if page == 1:
        for line in exam.get("front", []):
            yield "text", line
    questions = {q["id"]: q for q in exam["questions"]}
    for column in exam["pages"][page - 1]:
        for identifier in column:
            q = questions[identifier]
            yield "label", q["label"]
            for kind, value in q["blocks"]:
                if kind == "fig":
                    yield "fig", value
                elif kind in ("choices", "long"):
                    for i, line in enumerate(value):
                        yield "text", MARKS[i] + " " + line
                else:
                    if kind == "view":
                        yield "text", "<보기>"
                    for line in strings(value):
                        yield "text", line
    if page == len(exam["pages"]):
        for line in exam.get("closing", []):
            yield "text", line


def content_strings(exam):
    for page in range(1, len(exam["pages"]) + 1):
        for kind, value in page_items(exam, page):
            if kind != "fig":
                yield value
