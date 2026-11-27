"""Import integrity and packaging checks for the combined exam application."""

import json
from copy import deepcopy
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from scripts.build_all_quizzes import ROOT, build, collect_catalog, extract_array, parse_legacy_question


def normalize(value):
    return re.sub(r"\s+", "", value).casefold()


class CombinedQuizTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog, cls.report = collect_catalog()

    def test_all_class_section_and_chapter_counts(self):
        self.assertEqual([b["id"] for b in self.catalog["classes"]], ["4", "3", "2"])
        self.assertEqual(self.report["total_questions"], 7099)
        self.assertEqual([b["questions"] for b in self.report["classes"]], [1527, 2420, 3152])
        self.assertEqual([len(b["sections"]) for b in self.catalog["classes"]], [2, 4, 6])
        self.assertEqual([len(s["chapters"]) for s in self.catalog["classes"][1]["sections"]], [15] * 4)
        self.assertEqual([len(s["chapters"]) for s in self.catalog["classes"][2]["sections"]], [12, 8, 10, 11, 9, 10])
        ids = [q["id"] for b in self.catalog["classes"] for s in b["sections"] for ch in s["chapters"] for q in ch["questions"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_legacy_text_and_answer_keys_are_preserved(self):
        restored_prompts = 0
        for bank in self.catalog["classes"][1:]:
            raw = (ROOT / "old_html" / f"{bank['name']} ABSA Quizlet.html").read_text()
            questions, answers = extract_array(raw, "questions"), extract_array(raw, "answers")
            for si, section in enumerate(bank["sections"]):
                for ci, chapter in enumerate(section["chapters"]):
                    self.assertEqual(len(chapter["questions"]), len(questions[si][ci]))
                    for qi, question in enumerate(chapter["questions"]):
                        location = f"{section['id']}/{ci + 1}/{qi + 1}"
                        self.assertEqual(question["answer"], chr(64 + answers[si][ci][qi]), location)
                        original = questions[si][ci][qi]
                        if location == "3A1/12/52":
                            original = original.replace("\nc atomic masses", "\nc. atomic masses")
                        reconstructed = question["question"] + "\n" + "\n".join(c["letter"] + ". " + c["text"] for c in question["choices"])
                        if re.match(r"^\s*a\. ", original):
                            restored_prompts += 1
                            self.assertTrue(question["question"].strip())
                            self.assertTrue(normalize(reconstructed).endswith(normalize(original)), location)
                            self.assertFalse(question["examEligible"])
                        else:
                            self.assertEqual(normalize(original), normalize(reconstructed), location)
        self.assertEqual(restored_prompts, 19)

    def test_extended_choices_lettered_prompts_and_joined_answers(self):
        second = self.catalog["classes"][2]
        sixth_answer = second["sections"][3]["chapters"][7]["questions"][39]
        self.assertEqual(sixth_answer["answer"], "F")
        self.assertEqual(len(sixth_answer["choices"]), 6)
        third = self.catalog["classes"][1]
        seven = third["sections"][2]["chapters"][5]["questions"][31]
        self.assertEqual(len(seven["choices"]), 7)
        self.assertEqual(seven["answer"], "F")
        statements = third["sections"][1]["chapters"][4]["questions"][7]
        self.assertIn("A. The trap body", statements["question"])
        self.assertEqual(len(statements["choices"]), 4)
        joined = third["sections"][3]["chapters"][4]["questions"][3]
        self.assertEqual([c["letter"] for c in joined["choices"]], list("ABCDE"))

    def test_diagram_questions_only_exclude_verified_matches(self):
        exclusions = []
        for bank in self.catalog["classes"]:
            for section in bank["sections"]:
                questions = [q for ch in section["chapters"] for q in ch["questions"]]
                eligible = {q["fingerprint"] for q in questions if q["examEligible"]}
                self.assertGreaterEqual(len(eligible), 100, section["id"])
                exclusions.extend((section["id"], q) for q in questions if not q["examEligible"])
        self.assertEqual(len(exclusions), 21)
        self.assertEqual({section for section, q in exclusions}, {"4A", "2B2", "2B3"})
        # The old 2A2 page omitted some image questions. Source positions differ;
        # a diagram marker must never be applied to an unrelated surviving item.
        a2 = self.catalog["classes"][2]["sections"][1]
        self.assertTrue(all(q["examEligible"] for ch in a2["chapters"] for q in ch["questions"]))

    def test_array_reader_handles_semicolons_quotes_and_brackets(self):
        source = r'''const sample = [["a; ]", "quote: \"hello\""], [1, 2,],]; otherCode();'''
        self.assertEqual(extract_array(source, "sample"), [["a; ]", 'quote: "hello"'], [1, 2]])
        with self.assertRaises((ValueError, SyntaxError)):
            extract_array("const sample = [arbitraryCode()];", "sample")

    def test_invalid_answer_or_incomplete_choices_fail(self):
        with self.assertRaises(ValueError):
            parse_legacy_question("Prompt\na. First\nb. Second", 3, "unknown")
        with self.assertRaises(ValueError):
            parse_legacy_question("Prompt\na. First\nc. Third", 1, "unknown")

    def test_combined_page_is_self_contained_and_reproducible(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "build"
            build(output)
            self.assertEqual(sorted(path.name for path in output.iterdir()), ["import_report.json", "index.html"])
            snapshots = {path.name: path.read_bytes() for path in output.iterdir()}
            text = (output / "index.html").read_text()
            self.assertNotIn("<!-- BANK_DATA -->", text)
            self.assertNotRegex(text, r'<script[^>]+src=|<link[^>]+stylesheet')
            payload = json.loads(re.search(r'<script id="bankData" type="application/json">(.*?)</script>', text, re.S)[1])
            self.assertEqual([bank["id"] for bank in payload["classes"]], ["4", "3", "2"])
            self.assertEqual(payload["edition"], "all")
            self.assertEqual(json.loads((output / "import_report.json").read_text()), self.report)
            build(output)
            self.assertTrue(all(path.read_bytes() == snapshots[path.name] for path in output.iterdir()))

    def test_build_escapes_script_delimiters(self):
        catalog = deepcopy(self.catalog)
        prompt = "What is </script><script>alert('x')</script> & <text>?"
        catalog["classes"][0]["sections"][0]["chapters"][0]["questions"][0]["question"] = prompt
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            with patch("scripts.build_all_quizzes.collect_catalog", return_value=(catalog, self.report)):
                build(output)
            text = (output / "index.html").read_text()
            self.assertNotIn(prompt, text)
            embedded = re.search(r'<script id="bankData" type="application/json">(.*?)</script>', text, re.S)[1]
            self.assertNotIn("<", embedded)
            self.assertNotIn("&", embedded)
            restored = json.loads(embedded)["classes"][0]["sections"][0]["chapters"][0]["questions"][0]["question"]
            self.assertEqual(restored, prompt)


if __name__ == "__main__":
    unittest.main()
