"""Portable regression checks. No COM, network, TeX or private test files needed."""

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from lxml import etree as E

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "mhwpx" / "scripts"))

from diagnostics import page_hints
from exam import build, digest, draw, input_hashes, preflight, record, verify
from figureprep.drawing import export_drawing_labels
from figureprep.render import validate_drawing
from figureprep.style import plan_profile
from model import load_exam, read_json
from proof import compare, contents, manuscript_tokens, section_tokens, sequence


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.example = ROOT / "examples" / "exam.json"
        self.example_pdf = self.example.with_name("practice.pdf")
        self.exam = load_exam(self.example)

    def test_example_input_and_repeated_equations(self):
        self.assertEqual(self.exam["source_sha256"], digest(self.example_pdf))
        self.exam["questions"][0]["blocks"].append(["p", "$x$와 $x$"])
        tokens = list(sequence(manuscript_tokens(self.exam, 1, {"graph": "picture"})))
        self.assertEqual(tokens.count(("eq", "x")), 2)
        self.assertLess(tokens.index(("fig", "picture")), tokens.index(("text", "①")))

    def test_invalid_source_stops_before_production(self):
        args = SimpleNamespace(manuscript=self.example, pdf=self.example, out=self.work / "out", workers=2)
        with self.assertRaisesRegex(ValueError, "source_sha256"):
            build(args)
        self.assertFalse(args.out.exists())

    def test_preflight_is_read_only_and_needs_no_worker(self):
        args = SimpleNamespace(manuscript=self.example, pdf=self.example_pdf)
        with patch("exam.program", side_effect=AssertionError), patch("exam.native_export") as native:
            exam, hashes = preflight(args)
            self.assertEqual(exam, self.exam)
            self.assertIn("graph", hashes["drawing_inputs"])
            native.assert_not_called()

    def test_invalid_drawing_stops_before_production(self):
        args = SimpleNamespace(
            manuscript=self.work / "exam.json", pdf=self.example_pdf, out=self.work / "out"
        )
        record(args.manuscript, self.exam)
        folder = self.work / "figures" / "graph"
        folder.mkdir(parents=True)
        record(folder / "plan.json", read_json(self.example.parent / "figures" / "graph" / "plan.json"))
        (folder / "geometry.tikz").write_text("% empty", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Drawing graph"):
            build(args)
        self.assertFalse(args.out.exists())

    def test_duplicate_json_member(self):
        path = self.work / "exam.json"
        path.write_text('{"title":"a","title":"b"}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            load_exam(path)

    def test_windows_figure_names_and_widths(self):
        path = self.work / "exam.json"
        for key, width in [("GRAPH", 10), ("aux", 10), ("cOm1", 10), ("extra", True)]:
            with self.subTest(key=key):
                self.exam["figures"][key] = {"width_mm": width}
                record(path, self.exam)
                with self.assertRaisesRegex(ValueError, "Windows figure ID|print width"):
                    load_exam(path)
                del self.exam["figures"][key]

    def test_label_coordinates_and_ids(self):
        path = self.example.parent / "figures" / "graph" / "plan.json"
        for update in [
            {"label_id": "Origin"},
            {"label_id": "PRN"},
            {"shift_bp": [1]},
            {"at": [True, 4]},
            {"at": [2, 3, 4]},
        ]:
            with self.subTest(update=update):
                plan = read_json(path)
                plan["labels"][-1].update(update)
                with self.assertRaises(ValueError):
                    validate_drawing(plan)
        with self.assertRaises(ValueError):
            plan_profile({"style_profile": "unknown"}, standalone=True)

    def test_no_figure_needs_no_drawing_tools(self):
        with (
            patch("exam.program", side_effect=AssertionError),
            patch("exam.export_drawing_labels") as labels,
        ):
            self.assertEqual(draw({}, self.example, self.work), {"workers": 0})
            labels.assert_not_called()
            self.assertEqual(read_json(self.work / "drawings.json"), [])

    def test_bracketed_headings_and_blank_fields_survive_composition(self):
        manuscript = self.work / "exam.json"
        sample = {
            "title": "【함수와 좌표 연습 평가】",
            "questions": [
                {
                    "id": "essay",
                    "label": "1.",
                    "blocks": [
                        ["q", "【논술형】\n풀이 과정"],
                        ["table", [["기호", "뜻"], ["【가】", "【보기】"]]],
                    ],
                },
            ],
            "pages": [[["essay"]]],
        }
        record(manuscript, sample)
        record(self.work / "drawings.json", [])
        (self.work / "equations.xml").write_text("<equations/>", encoding="utf8")
        script = ROOT / "skills" / "mhwpx" / "scripts" / "compose.py"
        subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), str(manuscript), str(self.work)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        section = contents(self.work / "candidate.hwpx")[0]
        expected = manuscript_tokens(sample, 1, {})
        compare(sequence(expected), sequence(section), "Manuscript", 1)
        self.assertIn(("text", "1. 【논술형】"), section)
        self.assertIn(("text", "(가)"), section)

    def test_interrupted_export_keeps_completed_groups(self):
        groups = []
        for key in ("done", "middle", "tail1", "tail2"):
            jobs = [(self.work / key, self.work / f"{key}.pdf")]
            groups.append(SimpleNamespace(native_jobs=jobs, label_jobs=jobs))
        batches = []

        def native(jobs, *, partial):
            self.assertTrue(partial)
            batches.append([job[0].name for job in jobs])
            states = (
                ["exported", "interrupted", "unstarted", "unstarted"]
                if len(batches) == 1
                else ["exported"] * len(jobs)
            )
            return [{"status": state} for state in states]

        with patch("figureprep.drawing.native_export", side_effect=native):
            result = export_drawing_labels(groups)
        self.assertEqual(batches, [["done", "middle", "tail1", "tail2"], ["middle"], ["tail1", "tail2"]])
        self.assertEqual([r["status"] for r in result.values()], ["exported"] * 4)

    def test_native_text_merging_preserves_object_order_and_table_spans(self):
        def tokens(body):
            return section_tokens(E.fromstring("<p>" + body + "</p>"), lambda key: key)

        eq = "<equation><script>x</script></equation>"
        a = tokens("<t>abc</t>" + eq + "<t><tab/>d</t>")
        b = tokens("<t>a</t><t>bc</t>" + eq + "<t><tab/></t><t>d</t>")
        self.assertEqual(a, b)
        c = tokens("<t>a</t>" + eq + "<t>bc<tab/>d</t>")
        with self.assertRaisesRegex(ValueError, "page 1"):
            compare(a, c, "round-trip", 1)
        cell = '<tbl><tr><tc><cellAddr rowAddr="0" colAddr="0"/><cellSpan colSpan="2"/></tc></tr></tbl>'
        self.assertNotEqual(tokens(cell), tokens(cell.replace('colSpan="2"', 'colSpan="1"')))

    def test_split_hints_keep_literal_scores(self):
        self.exam["questions"][0]["blocks"] = [["q", "함수의 최솟값은? [4.2점] [4.2점]"]]
        lines = [
            ("함수의최솟", [0, 0, 30, 10]),
            ("값은?[4.", [0, 14, 30, 24]),
            ("2점]", [0, 28, 20, 38]),
            ("[4.2점]", [0, 42, 20, 52]),
        ]
        self.assertCountEqual(
            [h["code"] for h in page_hints(self.exam, 1, lines)],
            ["score_standalone", "score_split", "korean_split"],
        )
        self.assertIn("score_unresolved", [h["code"] for h in page_hints(self.exam, 1, lines[:-1])])

    def test_verify_detects_changed_inputs_and_pages(self):
        args = SimpleNamespace(pdf=self.example_pdf, manuscript=self.example, out=self.work)
        folder = self.work / "review"
        folder.mkdir()
        pages = []
        for i, columns in enumerate(self.exam["pages"], 1):
            png = folder / f"page-{i:03}.png"
            png.write_bytes(b"render")
            text = png.with_suffix(".txt")
            text.write_bytes(b"prose")
            pages.append(
                {"page": i, "columns": columns, "png_sha256": digest(png), "text_sha256": digest(text)}
            )
        for name in ["exam.hwpx", "print.pdf"]:
            (self.work / name).write_bytes(name.encode())
        pdf = digest(self.work / "print.pdf")
        record(folder / "pages.json", {"pages": pages, "sha256": pdf})
        checks = dict(
            input_hashes(args.pdf, args.manuscript, self.exam),
            reopened=True,
            pages=len(pages),
            pdf_sha256=pdf,
            hwpx_sha256=digest(self.work / "exam.hwpx"),
            review_sha256=digest(folder / "pages.json"),
        )
        record(self.work / "checks.json", checks)
        verify(args)
        text.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Review page 2"):
            verify(args)
        text.write_bytes(b"prose")
        png.write_bytes(b"other version")
        with self.assertRaisesRegex(ValueError, "Review page 2"):
            verify(args)
        checks["drawing_inputs"]["graph"]["geometry.tikz"] = "old"
        record(self.work / "checks.json", checks)
        with self.assertRaisesRegex(ValueError, "drawing_inputs"):
            verify(args)


if __name__ == "__main__":
    unittest.main()
