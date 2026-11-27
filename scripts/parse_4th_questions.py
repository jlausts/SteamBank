"""Parse the original 4th Class question text without changing its answer keys."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
OPTION = re.compile(r"^\s*(\*)?([A-Ea-e])[.)]\s+(.+?)\s*$")
HEADING = re.compile(r"^(?:\.?B\d+(?:\.\d+)?|zB9|b3B9|11\.[56])\s+\S")
OTHER_HEADINGS = {
    "- Hot Water Heating System Equipment and Operation",
    "Pneumatic Controls for Heating Systems",
    "Hot Oil Systems",
    "Introduction to Gas Plants and Pulp Mills",
    "Steam Related Oil, Food, and Sawmill Processes",
}


class ParseError(ValueError):
    """Source formatting cannot be interpreted without guessing."""


def parse_bank(path: Path, section: str) -> tuple[dict, dict]:
    raw = path.read_text(encoding="utf-8-sig")
    lines = raw.splitlines()
    questions = []
    report = {
        "section": section,
        "source": f"questions/4th/{path.name}",
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "headings_omitted": [],
        "artifacts_omitted": [],
        "warnings": [],
        "formatting": [],
    }
    prompt: list[str] = []
    choices: list[dict] = []
    source_line = 0
    end_line = 0
    gap = False
    occurrences: Counter = Counter()

    def fail(message: str, line: int) -> None:
        raise ParseError(f"{path}:{line}: {message}")

    def finish() -> None:
        nonlocal prompt, choices, source_line, end_line, gap
        if not prompt and not choices:
            return
        if not prompt or not "\n".join(prompt).strip():
            fail("Question has no prompt", source_line)
        labels = [choice["letter"] for choice in choices]
        if labels != list("ABCDE"):
            fail(f"Expected one A–E answer set; found {labels}", source_line)
        correct = [choice["letter"] for choice in choices if choice["marked"]]
        if len(correct) != 1:
            fail(f"Expected exactly one starred answer; found {correct}", source_line)
        question = {
            "number": len(questions) + 1,
            "question": "\n".join(prompt).strip(),
            "choices": [
                {"letter": choice["letter"], "text": "\n".join(choice["lines"]).strip()}
                for choice in choices
            ],
            "answer": correct[0],
            "sourceLine": source_line,
            "sourceEndLine": end_line,
        }
        identity = json.dumps(
            [section, question["question"], question["choices"], question["answer"]],
            ensure_ascii=False,
            sort_keys=True,
        )
        digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
        occurrences[digest] += 1
        question["id"] = f"{section}-{digest}-{occurrences[digest]}"
        if occurrences[digest] > 1:
            report["warnings"].append({
                "line": source_line, "question": question["number"],
                "type": "duplicate", "detail": "Duplicate question retained in source order.",
            })
        if re.search(r"shown (?:below|in the diagram)", question["question"], re.I):
            question["notice"] = "This question refers to a diagram that is missing from the supplied text."
            report["warnings"].append({
                "line": source_line, "question": question["number"],
                "type": "missing_diagram", "detail": question["notice"],
            })
        if re.search(r"\*[A-Ea-e]\.", question["question"]):
            report["warnings"].append({
                "line": source_line, "question": question["number"],
                "type": "inline_marker", "detail": "Star inside the prompt preserved as source text.",
            })
        for choice in question["choices"]:
            if any(re.fullmatch(r"[\d\s]+", line) for line in choice["text"].splitlines()[1:]):
                choice["preserveSpacing"] = True
        questions.append(question)
        prompt, choices = [], []
        source_line = end_line = 0
        gap = False

    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            gap = True
            continue

        # The source has occasional headings, including three mistyped prefixes.
        # Record them, but do not invent a consistent chapter scheme from them.
        if HEADING.match(stripped) or stripped in OTHER_HEADINGS:
            finish()
            report["headings_omitted"].append({"line": lineno, "text": stripped})
            continue

        # One isolated "k" sits between complete questions in 4B.
        if stripped == "k" and gap and (not choices or choices[-1]["letter"] == "E"):
            finish()
            report["artifacts_omitted"].append({"line": lineno, "text": stripped})
            continue

        match = OPTION.match(line)
        # A blank line ends a question only after its full answer set.
        # Blank lines inside prompts, formulas and choices A–D are harmless.
        if choices and choices[-1]["letter"] == "E" and gap:
            finish()

        if source_line == 0:
            source_line = lineno
        end_line = lineno

        if match:
            letter = match[2].upper()
            # 4A's fire question has a lowercase a–d list in its prompt,
            # followed by the real uppercase A–E choices.
            if (
                letter == "A" and match[2].isupper() and choices
                and [choice["original_letter"] for choice in choices] == list("abcd")
                and not any(choice["marked"] for choice in choices)
            ):
                for choice in choices:
                    prompt.extend(choice["raw_lines"])
                choices = []
                report["formatting"].append({
                    "line": lineno, "type": "lettered_prompt_list",
                    "detail": "Lowercase a–d statements retained in the prompt; uppercase A–E are choices.",
                })
            expected = chr(ord("A") + len(choices))
            if letter != expected:
                fail(f"Expected choice {expected}; found {letter}", lineno)
            if not prompt:
                fail("Choice appears before a question prompt", lineno)
            choices.append({
                "letter": letter, "original_letter": match[2],
                "marked": bool(match[1]), "lines": [match[3]],
                "raw_lines": [stripped],
            })
        elif choices:
            # Keep stacked chemical subscripts aligned; do not reinterpret them.
            continuation = line.expandtabs(4).rstrip() if re.fullmatch(r"[\d\s]+", line) else stripped
            choices[-1]["lines"].append(continuation)
            choices[-1]["raw_lines"].append(stripped)
        else:
            prompt.append(stripped)
        gap = False

    finish()
    marked_answers = sum(bool(OPTION.match(line) and OPTION.match(line)[1]) for line in lines)
    if len(questions) != marked_answers:
        fail(f"Imported {len(questions)} questions but found {marked_answers} answer markers", 1)
    if not questions:
        fail("No questions found", 1)
    report["question_count"] = len(questions)
    report["marked_answer_count"] = marked_answers
    report["choice_count"] = sum(len(question["choices"]) for question in questions)
    return {"id": section, "name": f"{section} — Part {section[-1]}", "questions": questions}, report
