#!/usr/bin/env python3
"""Browser checks for the combined SteamBank app; requires Python Playwright."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Chromium-compatible browser executable")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    errors, requests = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser, headless=True)

        def open_page(init="", width=1280):
            context = browser.new_context(viewport={"width": width, "height": 900})
            context.add_init_script("try { localStorage.setItem('question_bank_progress', 'old-class-sentinel'); } catch (error) {}")
            if init:
                context.add_init_script(init)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(request.url))
            page.goto((ROOT / "new_tests/index.html").as_uri())
            return context, page

        def choose(page, class_id, section, mode="exam", chapter=None):
            page.locator(f'.class-card[data-class="{class_id}"]').click()
            page.locator(f'input[name="section"][value="{section}"]').check()
            page.locator(f'input[name="mode"][value="{mode}"]').check()
            if chapter:
                page.locator(f'input[name="chapter"][value="{chapter}"]').check()
            page.locator("#startButton").click()

        def answer(page, letter):
            page.locator(f'.answer-button[data-letter="{letter}"]').click()

        def stat(page, label):
            return page.locator(f'[data-stat="{label}"] strong')

        context, page = open_page()
        expect(page.locator("#classView")).to_be_visible()
        assert page.locator(".class-card").evaluate_all("cards => cards.map(card => card.dataset.class)") == ["4", "3", "2"]
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "start.png"), full_page=True)
        # Exercise the real selection function across every section with a seeded
        # random stream, including chapters with only five or nine questions.
        sampled = page.evaluate("""() => {
            let seed = 93452;
            const random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
            let exams = 0;
            for (const bank of classes) for (const section of bank.sections) {
                const allowed = new Set(allQuestions(section).map(q => q.id));
                const signatures = new Set();
                for (let trial = 0; trial < 25; trial++) {
                    const exam = makeExam(section, 100, random);
                    if (exam.length !== 100 || new Set(exam.map(q => q.id)).size !== 100 || new Set(exam.map(q => q.fingerprint)).size !== 100) throw Error('Duplicate or wrong length: ' + section.id);
                    if (exam.some(q => !allowed.has(q.id) || !q.examEligible)) throw Error('Foreign or ineligible question');
                    const counts = section.chapters.map(ch => exam.filter(q => q.chapterId === ch.id).length);
                    if (counts.some(n => n === 0)) throw Error('Missing chapter');
                    const chapterRuns = exam.filter((q, i) => i === 0 || q.chapterId !== exam[i - 1].chapterId).map(q => q.chapterId);
                    if (chapterRuns.join(',') !== section.chapters.map(ch => ch.id).join(',')) throw Error('Questions are not grouped in chapter order: ' + section.id);
                    const uncapped = section.chapters.map((ch, i) => ({count: counts[i], capacity: new Set(ch.questions.filter(q=>q.examEligible).map(q=>q.fingerprint)).size})).filter(item => item.capacity >= Math.ceil(100 / section.chapters.length) + 2);
                    if (uncapped.length && Math.max(...uncapped.map(x=>x.count)) - Math.min(...uncapped.map(x=>x.count)) > 2) throw Error('Unbalanced chapter selection: ' + section.id);
                    if (section.id === '3B2' && counts[12] !== 5) throw Error('Short chapter was not used fully');
                    if (section.id === '2A2' && counts[7] !== 9) throw Error('Nine-question chapter was not used fully');
                    signatures.add(exam.map(q=>q.id).join(','));
                    exams++;
                }
                if (signatures.size !== 25) throw Error('Repeated exam selection');
            }
            const source = classes[0].sections[0].chapters[0].questions.filter(q=>q.examEligible).slice(0, 20);
            const overlapping = { chapters: [{questions: source.slice(0, 5)}, {questions: source}, {questions: source}] };
            if (new Set(makeExam(overlapping, 20, random).map(q=>q.fingerprint)).size !== 20) throw Error('Cross-chapter duplicates');
            let rejected = false;
            try { makeExam(overlapping, 21, random); } catch (error) { rejected = true; }
            if (!rejected) throw Error('Insufficient bank not rejected');
            return exams;
        }""")
        assert sampled == 300
        print("PASS: 300 generated exams across all 12 sections; 100 distinct questions, grouped and balanced chapters, and short-chapter handling", flush=True)

        page.locator('[data-class="3"]').click()
        expect(page.locator("select, footer, #quizStatus, #sessionProgress")).to_have_count(0)
        expect(page.locator('input[name="mode"][value="practice"]')).to_have_count(0)
        expect(page.locator('.mode-card strong').last).to_have_text("100 random questions")
        expect(page.locator('#sectionOptions .selection-option')).to_have_count(4)
        expect(page.locator('#sectionOptions .selection-option:has(input:checked)')).to_have_count(1)
        page.locator('input[name="section"][value="3A2"]').check()
        expect(page.locator('input[name="section"][value="3A1"]')).not_to_be_checked()
        expect(page.locator('input[name="section"][value="3A2"]')).to_be_checked()
        page.locator('input[name="section"][value="3A1"]').check()
        expect(page.locator("#chapterModeCard")).to_be_visible()
        page.locator('input[value="chapter"]').check()
        expect(page.locator("#chapterField")).to_be_visible()
        expect(page.locator('#chapterOptions .selection-option')).to_have_count(15)
        page.locator('input[name="chapter"][value="3A1-ch2"]').check()
        expect(page.locator('#chapterOptions .selection-option:has(input:checked)')).to_have_count(1)
        expect(page.locator('input[name="chapter"][value="3A1-ch1"]')).not_to_be_checked()
        # Native radio buttons keep keyboard selection working as well.
        page.locator('input[name="chapter"][value="3A1-ch2"]').focus()
        page.keyboard.press("ArrowRight")
        expect(page.locator('input[name="chapter"][value="3A1-ch3"]')).to_be_checked()
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "chapters.png"), full_page=True)
        page.locator('input[value="exam"]').check()
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "setup.png"), full_page=True)
        page.locator("#startButton").click()
        expect(page.locator("#questionContext")).to_have_text(page.evaluate("active.section.name + ' · ' + active.section.chapters.find(ch => ch.id === currentQuestion.chapterId).name"))
        assert page.locator(".chapter-title").evaluate("element => getComputedStyle(element).textDecorationLine") == "underline"
        assert page.locator('#stats .stat').evaluate_all("items => items.map(item => item.dataset.stat)") == ["Remaining", "% correct"]
        expect(stat(page, "Remaining")).to_have_text("100")
        expect(stat(page, "% correct")).to_have_text("0%")
        expect(page.locator("#previousButton, #submitButton, #unansweredButton")).to_have_count(0)
        expect(page.locator(".nav-row button:visible")).to_have_count(2)
        expect(page.locator("#quitExamButton")).to_be_visible()
        expect(page.locator("#examProgressRow")).to_be_visible()
        expect(page.locator("#examProgress")).to_have_js_property("value", 0)
        expect(page.locator("#examProgressLabel")).to_have_count(0)
        expect(page.locator("#examProgressRow")).to_have_text("")
        expect(page.locator(".question-dot.unanswered:enabled")).to_have_count(100)
        exam = page.evaluate("active.questions")
        first = exam[0]
        wrong = next(c["letter"] for c in first["choices"] if c["letter"] != first["answer"])
        answer(page, wrong)
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + first["answer"])
        assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('feedbackBox').getBoundingClientRect().bottom")
        expect(page.locator(".answer-button.correct")).to_have_count(1)
        expect(page.locator(".answer-button.wrong")).to_have_count(1)
        expect(page.locator(".answer-button:disabled")).to_have_count(len(first["choices"]))
        expect(stat(page, "% correct")).to_have_text("0%")
        expect(stat(page, "Remaining")).to_have_text("99")
        expect(page.locator("#examProgress")).to_have_js_property("value", 1)
        expect(page.locator(".question-dot.wrong:enabled")).to_have_count(1)
        expect(page.locator(".question-dot.unanswered:enabled")).to_have_count(99)
        # Disabling the control and guarding the state transition both matter:
        # stale clicks, keyboard shortcuts and reloads must not rescore answers.
        page.locator(f'.answer-button[data-letter="{first["answer"]}"]').dispatch_event("click")
        page.keyboard.press(first["answer"].lower())
        page.evaluate("letter => submitAnswer(letter)", first["answer"])
        assert page.evaluate("active.answers[currentQuestion.id]") == wrong
        assert page.evaluate("JSON.parse(localStorage.getItem(EXAM_KEY)).answers[currentQuestion.id]") == wrong
        expect(stat(page, "% correct")).to_have_text("0%")
        page.reload()
        expect(page.locator("#classView")).to_be_visible()
        expect(page.locator("#resumeButton")).to_have_text("Resume exam")
        expect(page.locator("#quitSavedExamButton")).to_be_visible()
        page.locator("#resumeButton").click()
        assert page.evaluate("active.questions.map(q=>q.id)") == [q["id"] for q in exam]
        assert page.evaluate("active.index") == 0
        expect(stat(page, "Remaining")).to_have_text("99")
        expect(stat(page, "% correct")).to_have_text("0%")
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + first["answer"])
        expect(page.locator(".answer-button:disabled")).to_have_count(len(first["choices"]))
        page.keyboard.press(first["answer"])
        assert page.evaluate("active.answers[currentQuestion.id]") == wrong
        page.locator("#questionGrid button").nth(2).click()
        assert page.evaluate("active.index") == 2
        answer(page, exam[2]["answer"])
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        expect(stat(page, "% correct")).to_have_text("50%")
        expect(page.locator("#examProgress")).to_have_js_property("value", 2)
        expect(page.locator(".question-dot.correct:enabled")).to_have_count(1)
        expect(page.locator(".question-dot.wrong:enabled")).to_have_count(1)
        expect(page.locator(".question-dot.unanswered:enabled")).to_have_count(98)
        assert page.locator(".question-dot.unanswered").first.evaluate("e=>getComputedStyle(e, '::before').backgroundColor") == "rgb(12, 73, 185)"
        assert page.locator(".question-dot.correct").first.evaluate("e=>getComputedStyle(e, '::before').backgroundColor") == "rgb(40, 122, 50)"
        assert page.locator(".question-dot.wrong").first.evaluate("e=>getComputedStyle(e, '::before').backgroundColor") == "rgb(199, 53, 53)"
        page.locator("#questionGrid button").nth(99).click()
        expect(page.locator(".chapter-title")).to_have_text(page.evaluate("active.section.chapters.find(ch => ch.id === currentQuestion.chapterId).name"))
        expect(page.locator("#nextButton")).to_be_enabled()
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 1  # wraps around, skipping answered question 0
        # Red and green dots allow review without changing answers or accuracy.
        answers_before_review = page.evaluate("active.answers")
        page.locator("#questionGrid button").nth(0).click()
        assert page.evaluate("active.index") == 0
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + first["answer"])
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        expect(page.locator(f'.answer-button[data-letter="{wrong}"]')).to_have_attribute("aria-pressed", "true")
        page.keyboard.press(first["answer"])
        page.locator(f'.answer-button[data-letter="{first["answer"]}"]').dispatch_event("click")
        page.locator("#questionGrid button").nth(2).click()
        assert page.evaluate("active.index") == 2
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        page.keyboard.press(next(c["letter"] for c in exam[2]["choices"] if c["letter"] != exam[2]["answer"]))
        assert page.evaluate("active.answers") == answers_before_review
        assert page.evaluate("JSON.parse(localStorage.getItem(EXAM_KEY)).answers") == answers_before_review
        expect(stat(page, "Remaining")).to_have_text("98")
        expect(stat(page, "% correct")).to_have_text("50%")
        expect(page.locator("#examProgress")).to_have_js_property("value", 2)
        page.reload()
        page.locator("#resumeButton").click()
        assert page.evaluate("active.index") == 2
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        assert page.evaluate("active.answers") == answers_before_review
        page.locator("#questionGrid button").nth(0).click()
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 1
        # Finish a known 75-correct/25-wrong paper through actual answer buttons.
        # The 98 remaining questions must each appear once, without a submit step.
        seen = {0, 2}
        for _ in range(98):
            index = page.evaluate("active.index")
            assert index not in seen
            seen.add(index)
            question = exam[index]
            letter = question["answer"] if 1 <= index <= 75 else next(c["letter"] for c in question["choices"] if c["letter"] != question["answer"])
            answer(page, letter)
            if not page.evaluate("active.submitted"):
                page.locator("#nextButton").click()
        assert len(seen) == 100
        assert page.evaluate("active.submitted")
        assert page.evaluate("JSON.parse(localStorage.getItem(EXAM_KEY)).submitted")
        expect(stat(page, "Remaining")).to_have_text("0")
        expect(stat(page, "% correct")).to_have_text("75%")
        expect(page.locator("#examProgress")).to_have_js_property("value", 100)
        expect(page.locator(".question-dot.unanswered")).to_have_count(0)
        expect(page.locator(".question-dot.correct:enabled")).to_have_count(75)
        expect(page.locator(".question-dot.wrong:enabled")).to_have_count(25)
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + exam[99]["answer"])
        # Completed exams also keep their dots available for locked review.
        completed_answers = page.evaluate("active.answers")
        page.locator("#questionGrid button").nth(2).click()
        assert page.evaluate("active.index") == 2
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        page.locator("#questionGrid button").nth(0).click()
        assert page.evaluate("active.index") == 0
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + first["answer"])
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        page.evaluate("submitAnswer(currentQuestion.answer)")
        assert page.evaluate("active.answers") == completed_answers
        assert page.evaluate("JSON.parse(localStorage.getItem(EXAM_KEY)).submitted")
        expect(stat(page, "Remaining")).to_have_text("0")
        expect(stat(page, "% correct")).to_have_text("75%")
        expect(page.locator("#nextButton")).to_have_text("View results")
        expect(page.locator("#quitExamButton")).not_to_be_visible()
        assert page.evaluate("Object.keys(progress).length") == 0
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "exam.png"), full_page=True)
        page.locator("#nextButton").click()
        expect(page.locator("#resultScore")).to_have_text("75 / 100")
        expect(page.locator("#newExamButton")).to_have_text("Practice exam again")
        expect(page.locator("#resultDetail")).to_have_text("75 correct · 25 incorrect · 0 unanswered")
        expect(page.get_by_role("checkbox", name="Show correct answers", exact=True)).not_to_be_checked()
        expect(page.locator(".review-card")).to_have_count(25)
        expect(page.locator(".review-card.correct")).to_have_count(0)
        page.locator("#showCorrectAnswers").check()
        expect(page.locator(".review-card")).to_have_count(100)
        expect(page.locator(".review-card.correct")).to_have_count(75)
        page.locator("#showCorrectAnswers").uncheck()
        expect(page.locator(".review-card")).to_have_count(25)
        expect(page.locator("#resultScore")).to_have_text("75 / 100")
        assert page.locator("#chapterResultsBody tr").evaluate_all("rows => rows.reduce((sum, row) => sum + Number(row.cells[1].textContent), 0)") == 100
        assert page.locator("#chapterResultsBody tr").evaluate_all("rows => rows.reduce((sum, row) => sum + Number(row.cells[2].textContent), 0)") == 75
        expect(page.locator("#chapterResults th")).to_have_text(["Chapter", "Questions", "Correct", "% correct"])
        chapters = page.evaluate("active.section.chapters.map(ch => ({id: ch.id, name: ch.name}))")
        for row_index, chapter in enumerate(chapters):
            indexes = [i for i, q in enumerate(exam) if q["chapterId"] == chapter["id"]]
            correct = sum(1 <= i <= 75 for i in indexes)
            percent = str(int(correct / len(indexes) * 100 + 0.5)) + "%"
            expect(page.locator("#chapterResultsBody tr").nth(row_index).locator("td")).to_have_text([chapter["name"], str(len(indexes)), str(correct), percent])
        expect(page.locator("#chapterResults")).to_have_js_property("open", True)
        expect(page.locator("#chapterResults table")).to_be_visible()
        assert page.locator("#showCorrectAnswers").evaluate("checkbox => checkbox.getBoundingClientRect().top > document.getElementById('chapterResults').getBoundingClientRect().bottom")
        if args.screenshots:
            page.locator("#chapterResults").scroll_into_view_if_needed()
            page.screenshot(path=str(args.screenshots / "results.png"))
        for width in (375, 320):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            assert page.locator("#chapterResults .table-scroll").evaluate("element => element.scrollWidth <= element.clientWidth"), width
        if args.screenshots:
            page.locator("#chapterResultsBody tr").last.scroll_into_view_if_needed()
            page.screenshot(path=str(args.screenshots / "phone-results.png"))
        page.set_viewport_size({"width": 1280, "height": 900})
        page.locator("#showCorrectAnswers").check()
        page.locator("#chapterResults summary").click()
        expect(page.locator("#chapterResults")).to_have_js_property("open", False)
        page.reload()
        expect(page.locator("#resumeButton")).to_have_text("View results")
        expect(page.locator("#quitSavedExamButton")).not_to_be_visible()
        page.locator("#resumeButton").click()
        expect(page.locator("#resultScore")).to_have_text("75 / 100")
        expect(page.locator("#chapterResults")).to_have_js_property("open", True)
        expect(page.locator("#chapterResults table")).to_be_visible()
        expect(page.locator("#showCorrectAnswers")).not_to_be_checked()
        expect(page.locator(".review-card")).to_have_count(25)
        page.locator("#newExamButton").click()
        assert page.evaluate("active.questions.map(q=>q.id)") != [q["id"] for q in exam]
        expect(stat(page, "Remaining")).to_have_text("100")
        expect(stat(page, "% correct")).to_have_text("0%")
        assert page.evaluate("localStorage.getItem('question_bank_progress')") == "old-class-sentinel"
        # Both modes use the same single Next button below the answers.
        page.locator("#homeButton").click()
        page.locator('input[name="mode"][value="chapter"]').check()
        page.locator("#startButton").click()
        assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('answerButtons').getBoundingClientRect().bottom")
        expect(page.locator("#skipButton, #resetPracticeButton")).to_have_count(0)
        context.close()
        print("PASS: locked answers, all-dot review, chapter percentages, unchecked correct-answer filter, progress and automatic completion", flush=True)

        # A resumed session may have just one unanswered question in the middle.
        seed = {"version": 2, "classId": "3", "sectionId": "3A1", "questionIds": [q["id"] for q in exam], "answers": {q["id"]: q["answer"] for i, q in enumerate(exam) if i != 42}, "index": 41, "submitted": False}
        init = "localStorage.setItem('steambank_exam_v2_all', " + json.dumps(json.dumps(seed)) + ");"
        context, page = open_page(init=init)
        page.locator("#resumeButton").click()
        expect(stat(page, "Remaining")).to_have_text("1")
        expect(page.locator("#examProgress")).to_have_js_property("value", 99)
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 42
        expect(page.locator("#nextButton")).to_be_disabled()
        question = exam[42]
        answer(page, next(c["letter"] for c in question["choices"] if c["letter"] != question["answer"]))
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + question["answer"])
        expect(page.locator("#nextButton")).to_have_text("View results")
        page.locator("#nextButton").click()
        expect(page.locator("#resultScore")).to_have_text("99 / 100")
        context.close()
        # Old saved papers that already have 100 answers no longer need Submit.
        seed["answers"] = {q["id"]: q["answer"] for q in exam}
        context, page = open_page(init="localStorage.setItem('steambank_exam_v2_all', " + json.dumps(json.dumps(seed)) + ");")
        expect(page.locator("#resumeButton")).to_have_text("View results")
        page.locator("#resumeButton").click()
        expect(page.locator("#resultScore")).to_have_text("100 / 100")
        expect(page.locator("#showCorrectAnswers")).not_to_be_checked()
        expect(page.locator(".review-card")).to_have_count(0)
        expect(page.locator("#reviewSummary")).to_have_text("Every answer was correct. Select Show correct answers to review all questions.")
        page.locator("#showCorrectAnswers").check()
        expect(page.locator(".review-card.correct")).to_have_count(100)
        context.close()
        print("PASS: one-question remainder, locked saved answers and completion of older saved sessions", flush=True)

        def fresh_chapter(page, count=5):
            expect(page.locator("#quizView")).to_be_visible()
            expect(stat(page, "Remaining")).to_have_text(str(count))
            expect(stat(page, "% correct")).to_have_text("0%")
            expect(page.locator("#examProgress")).to_have_js_property("max", count)
            expect(page.locator("#examProgress")).to_have_js_property("value", 0)
            expect(page.locator(".question-dot.unanswered")).to_have_count(count)
            expect(page.locator("#questionGrid button").first).to_have_attribute("aria-current", "true")
            expect(page.locator("#skipButton, #resetPracticeButton")).to_have_count(0)
            expect(page.locator("#questionNavigation button:visible")).to_have_count(1)
            expect(page.locator("#quitExamButton")).not_to_be_visible()
            assert page.evaluate("active.index") == 0
            assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('answerButtons').getBoundingClientRect().bottom")

        random_init = "let practiceSeed = 73427; Math.random = () => { practiceSeed = (Math.imul(practiceSeed, 1664525) + 1013904223) >>> 0; return practiceSeed / 4294967296; };"
        context, page = open_page(init=random_init)
        choose(page, "3", "3B2", "chapter", "3B2-ch13")
        fresh_chapter(page)
        chapter_questions = page.evaluate("active.questions")
        order = [q["id"] for q in chapter_questions]
        source_order = page.evaluate("active.chapter.questions.map(q => q.id)")
        assert sorted(order) == sorted(source_order)
        assert order != source_order
        expect(page.locator("#examProgressRow")).to_be_visible()
        expect(page.locator("#questionContext")).to_have_text(page.evaluate("active.section.name + ' · ' + active.chapter.name"))
        page.locator("#autoAdvance").uncheck()
        first = chapter_questions[0]
        wrong = next(c["letter"] for c in first["choices"] if c["letter"] != first["answer"])
        answer(page, wrong)
        expect(page.locator("#questionGrid button").nth(0)).to_have_class("question-dot wrong")
        expect(page.locator("#examProgress")).to_have_js_property("value", 1)
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + first["answer"])
        assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('feedbackBox').getBoundingClientRect().bottom")
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 1
        assert page.evaluate("currentQuestion.id") == order[1]
        expect(page.locator("#questionGrid button").nth(1)).to_have_attribute("aria-current", "true")
        answer(page, chapter_questions[1]["answer"])
        expect(page.locator("#questionGrid button").nth(1)).to_have_class("question-dot correct")
        expect(stat(page, "% correct")).to_have_text("50%")
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 2
        # Jumping to a blue dot leaves earlier unanswered questions available.
        page.locator("#questionGrid button").nth(4).click()
        assert page.evaluate("currentQuestion.id") == order[4]
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 2
        # Red and green dots still allow review, with answers locked in place.
        page.locator("#questionGrid button").nth(0).click()
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        expect(page.locator(f'.answer-button[data-letter="{wrong}"]')).to_have_attribute("aria-pressed", "true")
        page.locator(f'.answer-button[data-letter="{first["answer"]}"]').dispatch_event("click")
        page.keyboard.press(first["answer"])
        page.evaluate("submitAnswer(currentQuestion.answer)")
        assert page.evaluate("id => progress[id].answer", first["id"]) == wrong
        assert page.evaluate("id => progress[id].attempts", first["id"]) == 1
        expect(stat(page, "Remaining")).to_have_text("3")
        expect(stat(page, "% correct")).to_have_text("50%")
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "chapter-practice.png"), full_page=True)
        for width in (375, 320):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            assert page.locator(".question-dot").first.evaluate("e => e.getBoundingClientRect().width >= 24 && e.getBoundingClientRect().height >= 24")
            assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('feedbackBox').getBoundingClientRect().bottom")
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "phone-chapter.png"), full_page=True)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.locator("#questionGrid button").nth(1).click()
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        page.locator("#nextButton").click()
        for index in range(2, 5):
            assert page.evaluate("active.index") == index
            assert page.evaluate("currentQuestion.id") == order[index]
            expect(page.locator("#questionGrid button").nth(index)).to_have_attribute("aria-current", "true")
            assert page.evaluate("active.questions.map(q => q.id)") == order
            answer(page, chapter_questions[index]["answer"])
            page.keyboard.press(chapter_questions[index]["answer"])
            if index == 4:
                expect(page.locator("#nextButton")).to_have_text("View results")
                expect(page.locator("#examProgress")).to_have_js_property("value", 5)
                expect(page.locator(".question-dot.correct")).to_have_count(4)
                expect(stat(page, "Remaining")).to_have_text("0")
            page.locator("#nextButton").click()
        expect(page.locator("#resultsView")).to_be_visible()
        expect(page.locator("#resultScore")).to_have_text("4 / 5")
        expect(page.locator("#resultPercent")).to_have_text("80% correct")
        expect(page.locator("#resultDetail")).to_have_text("4 correct · 1 incorrect · 0 unanswered")
        expect(page.locator("#chapterResults")).not_to_be_visible()
        expect(page.locator("#newExamButton")).to_have_text("Practice chapter again")
        expect(page.locator("#showCorrectAnswers")).not_to_be_checked()
        expect(page.locator(".review-card")).to_have_count(1)
        expect(page.locator(".review-question")).to_have_text(first["question"])
        chosen = next(c for c in first["choices"] if c["letter"] == wrong)
        key = next(c for c in first["choices"] if c["letter"] == first["answer"])
        expect(page.locator(".review-answer.wrong")).to_have_text("Your answer: " + wrong + ". " + chosen["text"])
        expect(page.locator(".review-answer.correct")).to_have_text("Correct answer: " + key["letter"] + ". " + key["text"])
        page.locator("#showCorrectAnswers").check()
        expect(page.locator(".review-card")).to_have_count(5)
        page.locator("#showCorrectAnswers").uncheck()
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "chapter-results.png"), full_page=True)
        assert page.evaluate("Object.values(progress).reduce((sum, record) => sum + record.attempts, 0)") == 5
        assert page.evaluate("active.chapter.questions.map(q => q.id)") == source_order
        # Retry and Start chapter both create fresh attempts, including after reload.
        page.locator("#newExamButton").click()
        fresh_chapter(page)
        assert page.evaluate("active.questions.map(q => q.id)") != order
        assert page.evaluate("Object.keys(progress).length") == 0
        answer(page, page.evaluate("currentQuestion.answer"))
        page.locator("#homeButton").click()
        page.locator('input[name="chapter"][value="3B2-ch13"]').check()
        expect(page.locator("#setupSummary")).to_contain_text("Start fresh")
        page.locator("#startButton").click()
        fresh_chapter(page)
        assert page.evaluate("Object.keys(progress).length") == 0
        answer(page, page.evaluate("currentQuestion.answer"))
        page.reload()
        choose(page, "3", "3B2", "chapter", "3B2-ch13")
        fresh_chapter(page)
        assert page.evaluate("Object.keys(progress).length") == 0
        for index in range(4):
            assert page.evaluate("active.index") == index
            answer(page, page.evaluate("currentQuestion.answer"))
            page.locator("#nextButton").click()
        expect(page.locator("#nextButton")).to_be_disabled()
        page.locator("#autoAdvance").check()
        answer(page, page.evaluate("currentQuestion.answer"))
        expect(page.locator("#resultsView")).to_be_visible()
        expect(page.locator("#resultScore")).to_have_text("5 / 5")
        expect(page.locator(".review-card")).to_have_count(0)
        # Auto-next follows the same ordered dots and stops when reviewing or leaving.
        page.locator("#newExamButton").click()
        fresh_chapter(page)
        answer(page, page.evaluate("currentQuestion.answer"))
        page.wait_for_function("active.index === 1")
        expect(page.locator("#questionGrid button").nth(1)).to_have_attribute("aria-current", "true")
        answer(page, page.evaluate("currentQuestion.answer"))
        page.locator("#questionGrid button").nth(0).click()
        page.wait_for_timeout(1400)
        assert page.evaluate("active.index") == 0
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 2
        answer(page, page.evaluate("currentQuestion.answer"))
        page.locator("#homeButton").click()
        page.wait_for_timeout(1400)
        expect(page.locator("#setupView")).to_be_visible()
        other_question = page.evaluate("classes.find(bank => bank.id === '3').sections.find(section => section.id === '3B2').chapters[0].questions[0]")
        context.close()
        print("PASS: shuffled chapter attempts with sequential dots, one Next below feedback, fresh starts and retries, locked review and automatic completion", flush=True)

        # Existing progress for the chosen chapter is reset, including older records;
        # other chapters and the saved 100-question exam are untouched.
        legacy_records = {
            q["id"]: {"attempts": 1, "correct": 1, "wrong": 0, "learned": True, "missed": False}
            for q in chapter_questions
        }
        other_record = {"attempts": 1, "correct": 1, "wrong": 0, "learned": True, "missed": False, "answer": other_question["answer"]}
        legacy_records[other_question["id"]] = other_record
        legacy = {"version": 2, "autoAdvance": False, "questions": legacy_records}
        init = "localStorage.setItem('steambank_practice_v2', " + json.dumps(json.dumps(legacy)) + "); localStorage.setItem('steambank_exam_v2_all', " + json.dumps(json.dumps(seed)) + ");"
        context, page = open_page(init=init)
        saved_exam_before = page.evaluate("localStorage.getItem(EXAM_KEY)")
        choose(page, "3", "3B2", "chapter", "3B2-ch13")
        fresh_chapter(page)
        assert page.evaluate("progress") == {other_question["id"]: other_record}
        assert page.evaluate("JSON.parse(localStorage.getItem(PROGRESS_KEY)).questions") == {other_question["id"]: other_record}
        assert page.evaluate("localStorage.getItem(EXAM_KEY)") == saved_exam_before
        context.close()
        print("PASS: chapter starts replace prior completion without changing other chapters or the saved exam", flush=True)

        context, page = open_page(init="Math.random = () => 31.1 / 47;")
        choose(page, "3", "3B1", "chapter", "3B1-ch6")
        extended_index = page.evaluate("active.questions.findIndex(q => q.id === active.chapter.questions[31].id)")
        page.locator("#questionGrid button").nth(extended_index).click()
        expect(page.locator(".answer-button")).to_have_count(7)
        assert page.evaluate("currentQuestion.answer") == "F"
        page.locator("#questionText").focus()
        page.keyboard.press("f")
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        assert page.evaluate("progress[currentQuestion.id].answer") == "F"
        before = page.evaluate("currentQuestion.id")
        page.wait_for_function("id => currentQuestion.id !== id", arg=before)
        assert page.evaluate("active.index") == (extended_index + 1) % 47
        context.close()

        context, page = open_page(init="Math.random = () => 17.1 / 56;", width=375)
        choose(page, "2", "2B2", "chapter", "2B2-ch1")
        diagram_index = page.evaluate("active.questions.findIndex(q => q.number === 18)")
        page.locator("#questionGrid button").nth(diagram_index).click()
        expect(page.locator("#sourceNotice")).to_be_visible()
        assert page.evaluate("currentQuestion.number") == 18
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#homeButton").click()
        page.locator("#homeButton").click()
        page.locator('[data-class="4"]').click()
        expect(page.locator("#chapterModeCard")).not_to_be_visible()
        expect(page.locator('.mode-card:visible')).to_have_count(1)
        expect(page.locator('#sectionOptions .selection-option')).to_have_count(2)
        page.locator('input[value="exam"]').check()
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "phone-setup.png"), full_page=True)
        page.locator("#startButton").click()
        assert page.evaluate("active.questions.every(q=>q.examEligible && !q.notice)")
        expect(page.locator(".chapter-title")).to_have_count(0)
        expect(page.locator("#examNavigator")).to_be_visible()
        expect(page.locator(".question-dot")).to_have_count(100)
        page.locator("#questionGrid button").nth(99).click()
        assert page.evaluate("active.index") == 99
        expect(page.locator("#nextButton")).to_be_enabled()
        assert page.locator("#questionText").evaluate("element => element.getBoundingClientRect().top >= 0 && element.getBoundingClientRect().top < innerHeight")
        question = page.evaluate("currentQuestion")
        answer(page, next(c["letter"] for c in question["choices"] if c["letter"] != question["answer"]))
        page.locator("#nextButton").click()
        assert page.evaluate("active.index") == 0
        answer(page, page.evaluate("currentQuestion.answer"))
        expect(page.locator(".question-dot.correct")).to_have_count(1)
        expect(page.locator(".question-dot.wrong")).to_have_count(1)
        expect(stat(page, "% correct")).to_have_text("50%")
        page.locator("#questionGrid button").nth(99).click()
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + question["answer"])
        expect(page.locator(".answer-button:enabled")).to_have_count(0)
        page.locator("#questionGrid button").nth(0).click()
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        expect(stat(page, "% correct")).to_have_text("50%")
        for width in (375, 320):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            assert page.locator(".question-dot").first.evaluate("e => e.getBoundingClientRect().width >= 24 && e.getBoundingClientRect().height >= 24")
            assert page.locator("#nextButton").evaluate("button => button.getBoundingClientRect().top > document.getElementById('feedbackBox').getBoundingClientRect().bottom")
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "phone-exam.png"), full_page=True)
        context.close()
        print("PASS: A–G choices, automatic advance, 4th Class random exams, missing-diagram handling and phone layouts", flush=True)

        # Both Quit controls discard only the current saved exam, after confirmation.
        context, page = open_page()
        choose(page, "3", "3B2", "chapter", "3B2-ch13")
        page.locator("#autoAdvance").uncheck()
        answer(page, page.evaluate("currentQuestion.answer"))
        practice_before_quit = page.evaluate("localStorage.getItem(PROGRESS_KEY)")
        page.evaluate("localStorage.setItem('steambank_exam_v2_3', 'other-edition-sentinel')")
        page.locator("#homeButton").click()
        page.locator("#homeButton").click()
        choose(page, "4", "4A")
        answer(page, page.evaluate("currentQuestion.answer"))
        saved_before_quit = page.evaluate("localStorage.getItem(EXAM_KEY)")
        current_before_quit = page.evaluate("currentQuestion.id")
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.locator("#quitExamButton").click()
        expect(page.locator("#quizView")).to_be_visible()
        expect(stat(page, "Remaining")).to_have_text("99")
        assert page.evaluate("localStorage.getItem(EXAM_KEY)") == saved_before_quit
        assert page.evaluate("currentQuestion.id") == current_before_quit
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#quitExamButton").click()
        expect(page.locator("#setupView")).to_be_visible()
        expect(page.locator('input[name="section"][value="4A"]')).to_be_checked()
        expect(page.locator('input[name="mode"][value="exam"]')).to_be_checked()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        assert page.evaluate("active === null && savedExam === null && currentQuestion === null")
        assert page.evaluate("localStorage.getItem(EXAM_KEY)") is None
        assert page.evaluate("localStorage.getItem(PROGRESS_KEY)") == practice_before_quit
        assert page.evaluate("localStorage.getItem('steambank_exam_v2_3')") == "other-edition-sentinel"
        page.reload()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        choose(page, "4", "4A")
        expect(stat(page, "Remaining")).to_have_text("100")
        answer(page, page.evaluate("currentQuestion.answer"))
        page.locator("#homeButton").click()
        expect(page.locator("#quitSavedExamButton")).to_be_visible()
        page.reload()
        expect(page.locator("#classView")).to_be_visible()
        expect(page.locator("#resumeButton")).to_have_text("Resume exam")
        expect(page.locator("#quitSavedExamButton")).to_be_visible()
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            assert page.locator("#quitSavedExamButton").evaluate("button => { const resume = document.getElementById('resumeButton').getBoundingClientRect(); const quit = button.getBoundingClientRect(); return Math.abs(resume.top - quit.top) < 1 && quit.left > resume.right; }"), width
        if args.screenshots:
            page.screenshot(path=str(args.screenshots / "phone-resume.png"), full_page=True)
        saved_before_quit = page.evaluate("localStorage.getItem(EXAM_KEY)")
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.locator("#quitSavedExamButton").click()
        expect(page.locator("#resumeCard")).to_be_visible()
        assert page.evaluate("localStorage.getItem(EXAM_KEY)") == saved_before_quit
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#quitSavedExamButton").click()
        expect(page.locator("#setupView")).to_be_visible()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        assert page.evaluate("localStorage.getItem(EXAM_KEY)") is None
        assert page.evaluate("localStorage.getItem(PROGRESS_KEY)") == practice_before_quit
        assert page.evaluate("localStorage.getItem('steambank_exam_v2_3')") == "other-edition-sentinel"
        page.reload()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        context.close()
        print("PASS: in-exam and saved-exam Quit controls, confirmation cancellation, scoped removal, reload and phone layouts", flush=True)

        for class_id, section_count in (("4", 2), ("3", 4), ("2", 6)):
            context, page = open_page()
            page.locator(f'.class-card[data-class="{class_id}"]').click()
            expect(page.locator("#setupView")).to_be_visible()
            expect(page.locator('#sectionOptions .selection-option')).to_have_count(section_count)
            expect(page.locator("select, footer, #quizStatus, #sessionProgress")).to_have_count(0)
            page.locator("#startButton").click()
            assert page.evaluate("active.questions.length") == 100
            context.close()

        context, page = open_page(init="localStorage.setItem('steambank_practice_v2', 'bad JSON'); localStorage.setItem('steambank_exam_v2_all', '{}');")
        expect(page.locator("#storageNotice")).to_be_visible()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        choose(page, "2", "2A2")
        expect(page.locator("#quizView")).to_be_visible()
        context.close()
        context, page = open_page(init="Object.defineProperty(window, 'localStorage', {get() {throw new DOMException('Blocked', 'SecurityError');}});")
        choose(page, "4", "4B")
        answer(page, page.evaluate("currentQuestion.answer"))
        expect(stat(page, "Remaining")).to_have_text("99")
        expect(stat(page, "% correct")).to_have_text("100%")
        expect(page.locator("#storageNotice")).to_contain_text("could not save this exam")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#quitExamButton").click()
        expect(page.locator("#setupView")).to_be_visible()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        expect(page.locator("#storageNotice")).to_contain_text("could not remove its saved copy")
        context.close()
        assert not errors, errors
        assert not [url for url in requests if url.startswith(("http:", "https:"))], requests
        browser.close()
        print("PASS: all class banks, damaged/unavailable storage, no JavaScript errors and no external requests", flush=True)


if __name__ == "__main__":
    main()
