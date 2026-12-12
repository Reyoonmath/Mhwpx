"""Page-local review hints from the saved Hancom PDF. Never rewrite the source."""

import re
from itertools import pairwise

from model import page_items

SCORE = re.compile(r"\[\d+(?:\.\d+)?점\]")


def page_hints(exam, page, lines):
    # PDF extraction may omit spaces between Korean words. Match a known manuscript
    # word to both sides of a line break, even if an adjacent word is joined to it.
    words = set()
    expected = []
    for kind, value in page_items(exam, page):
        if kind == "fig":
            continue
        for prose in value.split("$")[::2]:
            words.update(re.findall(r"[가-힣]{2,}", prose))
            expected.extend(SCORE.findall("".join(prose.split())))

    words = sorted(words, key=lambda w: (-len(w), w))
    findings = []
    printed = []
    for text, box in lines:
        printed.extend(SCORE.findall(text))
        if SCORE.fullmatch(text):
            findings.append({"code": "score_standalone", "text": text, "box_pt": box})
    for (a, first), (b, second) in pairwise(lines):
        # Require a later nearby line in the same column, never the next column.
        height = max(first[3] - first[1], second[3] - second[1])
        if not (0 < second[1] - first[1] <= 3 * height and second[0] < first[2]):
            continue
        for match in SCORE.finditer(a + b):
            if match.start() < len(a) < match.end():
                printed.append(match.group())
                findings.append(
                    {"code": "score_split", "text": match.group(), "box_pt": first, "next_box_pt": second}
                )
        if not re.search("[가-힣]$", a) or not re.match("[가-힣]", b):
            continue
        for word in words:
            split = next(
                (i for i in range(1, len(word)) if a.endswith(word[:i]) and b.startswith(word[i:])), None
            )
            if split is not None:
                findings.append(
                    {
                        "code": "korean_split",
                        "word": word,
                        "before": word[:split],
                        "after": word[split:],
                        "box_pt": first,
                        "next_box_pt": second,
                    }
                )
                break
    # Repeated or quoted scores are compared as occurrences, never renumbered.
    if sorted(printed) != sorted(expected):
        findings.append({"code": "score_unresolved", "manuscript": expected, "printed": printed})
    return findings


def page_diagnostics(exam, page, number):
    lines = []
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            text = "".join(text.split())
            if text:
                lines.append((text, [round(v, 2) for v in line["bbox"]]))
    return page_hints(exam, number, lines)
