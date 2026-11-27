"""Checks for source fidelity and the irregular formatting in these banks."""

from pathlib import Path
import re
import tempfile
import unittest

from scripts.parse_4th_questions import OPTION, ROOT, ParseError, parse_bank


SIMPLE = "A question?\n  a. First\n  *b. Second\n  c. Third\n  d. Fourth\n  e. Fifth\n"


class ParserTests(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "4A.txt"
            path.write_text(text, encoding="utf-8")
            return parse_bank(path, "4A")

    def test_wrapped_choices_and_internal_blank_lines(self):
        text = SIMPLE.replace("First", "First line\n\tcontinued").replace(
            "  *b.", "\n\n  *b."
        ).replace("A question?", "A question?\n\n  i) first statement\n  ii) second statement")
        bank, _ = self.parse(text)
        question = bank["questions"][0]
        self.assertEqual(question["choices"][0]["text"], "First line\ncontinued")
        self.assertIn("ii) second statement", question["question"])
        self.assertEqual(question["answer"], "B")

    def test_lettered_prompt_is_not_an_extra_answer_set(self):
        text = "A fire can be stopped by:\n  a. One\n  b. Two\n  c. Three\n  d. Four\n" + SIMPLE.split("\n", 1)[1].upper()
        bank, report = self.parse(text)
        question = bank["questions"][0]
        self.assertEqual(len(question["choices"]), 5)
        self.assertIn("d. Four", question["question"])
        self.assertEqual(len(report["formatting"]), 1)

    def test_heading_without_blank_line_does_not_join_last_choice(self):
        bank, report = self.parse(SIMPLE + " B3.3 Basic Fittings\n\n" + SIMPLE)
        self.assertEqual(len(bank["questions"]), 2)
        self.assertEqual(bank["questions"][0]["choices"][-1]["text"], "Fifth")
        self.assertEqual(len(report["headings_omitted"]), 1)
        self.assertNotEqual(bank["questions"][0]["id"], bank["questions"][1]["id"])

    def test_bad_keys_and_missing_choices_fail(self):
        for text in (SIMPLE.replace("*b", "b"), SIMPLE.replace("a. First", "*a. First"), SIMPLE.replace("  c. Third\n", "")):
            with self.subTest(text=text), self.assertRaises(ParseError):
                self.parse(text)

    def test_missing_prompt_fails(self):
        with self.assertRaises(ParseError):
            self.parse(SIMPLE.split("\n", 1)[1])

    def test_ids_survive_reordering(self):
        other = SIMPLE.replace("A question?", "Another question?")
        first, _ = self.parse(SIMPLE + "\n\n" + other)
        second, _ = self.parse(other + "\n\n" + SIMPLE)
        self.assertEqual(first["questions"][0]["id"], second["questions"][1]["id"])

    def test_every_source_line_and_answer_is_accounted_for(self):
        for section, expected in (("4A", 300), ("4B", 1227)):
            with self.subTest(section=section):
                path = ROOT / f"questions/4th/{section}.txt"
                lines = path.read_text().splitlines()
                bank, report = parse_bank(path, section)
                self.assertEqual(len(bank["questions"]), expected)
                self.assertEqual(len({q["id"] for q in bank["questions"]}), expected)
                source_answers = [match[2].upper() for line in lines if (match := OPTION.match(line)) and match[1]]
                self.assertEqual(source_answers, [q["answer"] for q in bank["questions"]])
                accounted_for = {item["line"] for key in ("headings_omitted", "artifacts_omitted") for item in report[key]}
                for question in bank["questions"]:
                    numbers = range(question["sourceLine"], question["sourceEndLine"] + 1)
                    source = "\n".join(re.sub(r"^(\s*)\*([a-eA-E][.)])", r"\1\2", lines[n - 1]) for n in numbers)
                    parsed = question["question"] + "\n" + "\n".join(c["letter"] + ". " + c["text"] for c in question["choices"])
                    normalize = lambda text: re.sub(r"\s+", "", text).casefold()
                    self.assertEqual(normalize(source), normalize(parsed), f"{section} question {question['number']} loses source text")
                    accounted_for.update(n for n in numbers if lines[n - 1].strip())
                self.assertEqual(accounted_for, {n for n, line in enumerate(lines, 1) if line.strip()})

    def test_known_diagrams_and_chemical_layout(self):
        a, _ = parse_bank(ROOT / "questions/4th/4A.txt", "4A")
        b, _ = parse_bank(ROOT / "questions/4th/4B.txt", "4B")
        self.assertEqual([q["number"] for q in a["questions"] if q.get("notice")], [153, 159])
        chemical = next(q for q in b["questions"] if q["sourceLine"] == 5161)
        self.assertEqual(len(chemical["choices"]), 5)
        self.assertTrue(all(c.get("preserveSpacing") for c in chemical["choices"]))
        self.assertIn("3 2", chemical["choices"][0]["text"])


if __name__ == "__main__":
    unittest.main()
