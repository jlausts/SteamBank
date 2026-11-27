#!/usr/bin/env python3
"""Build the combined SteamBank prototype and its question import report."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import re

if __package__:
    from .parse_4th_questions import ROOT, parse_bank
else:
    from parse_4th_questions import ROOT, parse_bank


CLASS_NAMES = {"4": "4th Class", "3": "3rd Class", "2": "2nd Class"}
CHOICE = re.compile(r"^[ \t]*([A-Ga-g])[.)][ \t]*(.*)$", re.M)


def extract_array(source: str, name: str) -> list:
    """Read a string/number array without executing the old page's JavaScript."""
    match = re.search(r"\bconst\s+" + re.escape(name) + r"\s*=\s*(?=\[)", source)
    if not match:
        raise ValueError(f"Missing array: {name}")
    start, depth, quote, escaped = match.end(), 0, None, False
    for offset in range(start, len(source)):
        char = source[offset]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                result = ast.literal_eval(source[start:offset + 1])
                if not isinstance(result, list):
                    raise ValueError(f"{name} is not an array")
                return result
    raise ValueError(f"Unclosed array: {name}")


def fingerprint(question: dict) -> str:
    # Identical question/choice/key content is sampled only once per exam,
    # including when it appears in more than one chapter.
    value = [question["question"], [(c["letter"], c["text"]) for c in question["choices"]], question["answer"]]
    canonical = re.sub(r"\s+", " ", json.dumps(value, ensure_ascii=False)).casefold()
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]


def image_question_sources() -> dict:
    """Locate diagram references and prompts in the local numbered text banks."""
    records = {}
    for path in (ROOT / "questions/2nd").glob("*.txt"):
        section_id = "2" + path.stem.split()[0].upper()
        text = path.read_text()
        chapters = list(re.finditer(r"^Chapter\s+(\d+)\s*$", text, re.M))
        for i, match in enumerate(chapters):
            end = chapters[i + 1].start() if i + 1 < len(chapters) else len(text)
            chapter = text[match.end():end]
            starts = list(re.finditer(r"^(\d+)\. +", chapter, re.M))
            for j, start in enumerate(starts):
                stop = starts[j + 1].start() if j + 1 < len(starts) else len(chapter)
                raw = chapter[start.end():stop]
                if "[Image:" not in raw:
                    continue
                unstarred = re.sub(r"^(\s*)\*(?=[a-gA-G][.)])", r"\1", raw, flags=re.M)
                choice = CHOICE.search(unstarred)
                if not choice:
                    raise ValueError(f"{path}: diagram question has no choices")
                prompt = re.sub(r"\[Image:[^\]]+\]", "", unstarred[:choice.start()]).strip()
                location = f"{section_id}/{match[1]}/{start[1]}"
                records[location] = {"prompt": prompt, "source": str(path.relative_to(ROOT)), "choices": unstarred[choice.start():].strip()}
    return records


def parse_legacy_question(raw: str, answer: int, location: str) -> tuple[dict, list[str]]:
    changes = []
    text = raw
    if location == "3A1/12/52":
        old = "\nc atomic masses"
        if old not in text:
            raise ValueError(f"{location}: expected missing-C-period repair no longer matches")
        text = text.replace(old, "\nc. atomic masses", 1)
        changes.append("Restored the missing period after choice c.")
    if location in {"3B2/5/1", "3B2/5/4", "3B2/5/7", "3B2/5/9"}:
        text, count = re.subn(r":([b-e])\.\s+", r":\n\1. ", text)
        if not count:
            raise ValueError(f"{location}: expected joined-choice repair no longer matches")
        changes.append(f"Separated {count} answer labels joined to the preceding choice.")
    matches = list(CHOICE.finditer(text))
    # The final run starting with A is the answer set. Earlier lettered lists
    # are statements in the question (the old runtime treated them as buttons).
    starts = [i for i, match in enumerate(matches) if match[1].upper() == "A"]
    if not starts:
        raise ValueError(f"{location}: no answer set found")
    offset = starts[-1]
    if offset:
        changes.append("Kept the earlier lettered list in the question prompt.")
    matches = matches[offset:]
    letters = [match[1].upper() for match in matches]
    if len(letters) < 2 or letters != list("ABCDEFG")[:len(letters)]:
        raise ValueError(f"{location}: invalid choice labels {letters}")
    if type(answer) is not int or answer not in range(1, len(letters) + 1):
        raise ValueError(f"{location}: key {answer} does not identify a choice")
    question = text[:matches[0].start()].strip()
    if not question:
        raise ValueError(f"{location}: missing prompt")
    choices = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        choice_text = text[match.start(2):end].strip()
        if not choice_text:
            raise ValueError(f"{location}: empty choice {match[1]}")
        choices.append({"letter": match[1].upper(), "text": choice_text})
    if len(choices) > 5:
        changes.append(f"Included all {len(choices)} choices, including labels beyond E.")
    return {"question": question, "choices": choices, "answer": chr(64 + answer)}, changes


def load_legacy(path: Path, class_id: str) -> tuple[dict, dict]:
    source = path.read_text(encoding="utf-8")
    arrays = {name: extract_array(source, name) for name in ("questions", "answers", "sectionNames", "chapterNames")}
    if len({len(value) for value in arrays.values()}) != 1:
        raise ValueError(f"{path}: section arrays do not align")
    result = {"id": class_id, "name": CLASS_NAMES[class_id], "hasChapters": True, "sections": []}
    diagram_sources = image_question_sources() if class_id == "2" else {}
    normalize = lambda value: re.sub(r"\s+", "", value).casefold()
    diagram_text_lookup = {normalize(value["prompt"] + value["choices"]): value for value in diagram_sources.values()}
    report = {"class": class_id, "source": str(path.relative_to(ROOT)), "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "formatting": [], "sections": []}
    for si, raw_chapters in enumerate(arrays["questions"]):
        name = arrays["sectionNames"][si].strip()
        section_id = name.split(":", 1)[0].replace("-", "")
        section = {"id": section_id, "name": name.replace(f"{class_id}-", class_id, 1), "chapters": []}
        if len(raw_chapters) != len(arrays["answers"][si]) or len(raw_chapters) != len(arrays["chapterNames"][si]):
            raise ValueError(f"{section_id}: chapter arrays do not align")
        section_number = 0
        for ci, raw_questions in enumerate(raw_chapters):
            chapter = {"id": f"{section_id}-ch{ci + 1}", "name": arrays["chapterNames"][si][ci].strip(), "questions": []}
            if len(raw_questions) != len(arrays["answers"][si][ci]):
                raise ValueError(f"{chapter['id']}: question and answer counts differ")
            occurrences = Counter()
            for qi, raw in enumerate(raw_questions):
                location = f"{section_id}/{ci + 1}/{qi + 1}"
                restored = False
                first_choice = CHOICE.search(raw)
                missing_prompt = first_choice and not raw[:first_choice.start()].strip()
                # Several old chapters omitted diagram questions entirely, so
                # their question numbers no longer match the numbered source.
                # Match full content whenever the old prompt is available.
                source_diagram = diagram_sources.get(location) if missing_prompt else diagram_text_lookup.get(normalize(raw))
                if missing_prompt and source_diagram:
                    # The old B2/B3 HTML dropped the prompt as well as the image.
                    # Confirm the choices match before attaching the local prompt.
                    if normalize(raw) != normalize(source_diagram["choices"]):
                        raise ValueError(f"{location}: source choices do not match the prompt recovery")
                    raw = source_diagram["prompt"] + "\n" + raw
                    restored = True
                question, changes = parse_legacy_question(raw, arrays["answers"][si][ci][qi], location)
                if restored:
                    changes.append(f"Restored the missing prompt from {source_diagram['source']}.")
                if source_diagram:
                    question["notice"] = "This question refers to a diagram that is missing from the local question bank. It is included in practice only."
                    changes.append("Marked the missing-diagram question for practice only.")
                signature = fingerprint(question)
                occurrences[signature] += 1
                section_number += 1
                question.update({
                    "id": f"{chapter['id']}-{signature}-{occurrences[signature]}",
                    "fingerprint": signature, "number": qi + 1,
                    "sectionNumber": section_number, "chapterId": chapter["id"],
                    "examEligible": not bool(source_diagram),
                })
                chapter["questions"].append(question)
                if changes:
                    report["formatting"].append({"question": location, "changes": changes})
            section["chapters"].append(chapter)
        result["sections"].append(section)
        report["sections"].append({"id": section_id, "chapters": len(section["chapters"]), "questions": section_number})
    report["questions"] = sum(s["questions"] for s in report["sections"])
    return result, report


def collect_catalog() -> tuple[dict, dict]:
    fourth = {"id": "4", "name": "4th Class", "hasChapters": False, "sections": []}
    fourth_reports = []
    for section_id in ("4A", "4B"):
        bank, report = parse_bank(ROOT / f"questions/4th/{section_id}.txt", section_id)
        for question in bank["questions"]:
            question.update({"fingerprint": fingerprint(question), "chapterId": f"{section_id}-all", "sectionNumber": question["number"], "examEligible": not bool(question.get("notice"))})
        fourth["sections"].append({"id": section_id, "name": bank["name"], "chapters": [{"id": f"{section_id}-all", "name": "All questions", "questions": bank["questions"]}]})
        fourth_reports.append(report)
    classes, reports = [fourth], [{"class": "4", "questions": sum(len(s["chapters"][0]["questions"]) for s in fourth["sections"]), "sections": fourth_reports}]
    for class_id in ("3", "2"):
        bank, report = load_legacy(ROOT / "old_html" / f"{CLASS_NAMES[class_id]} ABSA Quizlet.html", class_id)
        classes.append(bank)
        reports.append(report)
    ids = [q["id"] for bank in classes for section in bank["sections"] for chapter in section["chapters"] for q in chapter["questions"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Question IDs must be globally unique")
    for bank in classes:
        for section in bank["sections"]:
            eligible = {q["fingerprint"] for ch in section["chapters"] for q in ch["questions"] if q["examEligible"]}
            if len(eligible) < 100:
                raise ValueError(f"{section['id']}: fewer than 100 distinct eligible questions")
    return {"schemaVersion": 2, "classes": classes}, {"total_questions": len(ids), "classes": reports}


def build(output_dir: Path = ROOT / "new_tests") -> dict:
    catalog, report = collect_catalog()
    template = (ROOT / "templates/exam_app.html").read_text()
    css = (ROOT / "templates/exam_app.css").read_text()
    script = (ROOT / "templates/exam_app.js").read_text()
    for marker in ("<!-- APP_CSS -->", "<!-- APP_SCRIPT -->", "<!-- BANK_DATA -->", "<!-- APP_TITLE -->"):
        if template.count(marker) != 1:
            raise ValueError(f"Expected exactly one template marker: {marker}")
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = {**catalog, "title": "SteamBank — Power Engineering", "edition": "all"}
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    page = template.replace("<!-- APP_CSS -->", css).replace("<!-- APP_SCRIPT -->", script).replace("<!-- BANK_DATA -->", encoded).replace("<!-- APP_TITLE -->", html.escape(payload["title"]))
    (output_dir / "index.html").write_text(page, encoding="utf-8")
    (output_dir / "import_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "new_tests")
    args = parser.parse_args()
    try:
        report = build(args.output_dir)
    except (ValueError, OSError, SyntaxError) as error:
        parser.exit(1, f"Build failed: {error}\n")
    print(f"Built index.html and import_report.json in {args.output_dir}")
    for bank in report["classes"]:
        print(f"  {CLASS_NAMES[bank['class']]}: {bank['questions']:,} questions")
    print(f"Total: {report['total_questions']:,} questions")


if __name__ == "__main__":
    main()
