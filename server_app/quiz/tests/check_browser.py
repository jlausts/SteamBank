#!/usr/bin/env python3
"""End-to-end checks against an isolated local test server/database (Python Playwright)."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright, expect
from browser_accounts import login_for_browser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--browser", default="/opt/microsoft/msedge/msedge")
    parser.add_argument("--screenshots", type=Path, default=Path("/tmp/steambank-server-qa"))
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{args.database.resolve()}?mode=ro", uri=True)
    errors, payloads = [], []

    def items(attempt):
        return db.execute("SELECT i.position, q.fingerprint, q.correct_answer FROM quiz_attemptitem i JOIN quiz_question q ON q.id=i.question_id WHERE i.attempt_id=? ORDER BY i.position", (attempt.replace("-", ""),)).fetchall()

    def answers(attempt):
        return db.execute("SELECT count(*) FROM quiz_answer a JOIN quiz_attemptitem i ON i.id=a.item_id WHERE i.attempt_id=?", (attempt.replace("-", ""),)).fetchone()[0]

    def count_history(attempt):
        return db.execute("SELECT sum(h.exam_uses) FROM quiz_questionhistory h JOIN quiz_attempt a ON a.learner_id=h.learner_id WHERE a.id=?", (attempt.replace("-", ""),)).fetchone()[0]

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.browser, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        def capture(response):
            if "/api/" in response.url and response.ok:
                try:
                    payloads.append((response.url, response.json(), response.headers))
                except Exception:
                    pass

        page.on("response", capture)

        def ready():
            page.wait_for_function("!busy")

        def click(selector):
            page.locator(selector).click()
            ready()

        def choose(class_id, section, mode="exam", chapter=None):
            click(f'.class-card[data-class="{class_id}"]')
            page.locator(f'input[name="section"][value="{section}"]').check()
            page.locator(f'input[name="mode"][value="{mode}"]').check()
            if chapter:
                page.locator(f'input[name="chapter"][value="{chapter}"]').check()
            click("#startButton")

        login_for_browser(page, args.url, args.database)
        ready()
        expect(page.locator(".class-card")).to_have_count(3)
        assert "bankData" not in page.content()
        # Progress is available from the global header, before choosing a bank.
        expect(page.locator(".header-actions #progressButton")).to_be_visible()
        click("#progressButton")
        expect(page.locator("#progressView")).to_be_visible()
        expect(page.locator("#progressBanks button")).to_have_count(3)
        expect(page.locator("#historyEmpty")).to_be_visible()
        click('#progressBanks [data-class="3"]')
        expect(page.locator('.progress-section-toggle')).to_have_count(4)
        click("#homeButton")
        choose("3", "3A1")
        first_id = page.evaluate("active.id")
        first_items = items(first_id)
        assert len(first_items) == 100
        expect(page.locator(".question-dot")).to_have_count(100)
        assert page.locator("#questionText").evaluate("el => getComputedStyle(el).userSelect") == "none"
        assert page.locator("#answerButtons").evaluate("el => getComputedStyle(el).userSelect") == "none"
        assert page.locator("#questionText").evaluate("el => !el.dispatchEvent(new Event('copy', {bubbles: true, cancelable: true}))")
        assert not page.evaluate("'feedback' in currentQuestion")
        expect(page.locator("#questionContext .chapter-title")).to_be_visible()
        key = first_items[0][2]
        wrong = page.locator(f'.answer-button:not([data-letter="{key}"])').first.get_attribute("data-letter")
        click(f'.answer-button[data-letter="{wrong}"]')
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + key)
        assert page.locator(".answer-button").evaluate_all("buttons => buttons.every(b => b.disabled)")
        page.keyboard.press(key)
        ready()
        assert answers(first_id) == 1
        click("#nextButton")
        assert page.evaluate("active.index") == 1
        click(".question-dot.wrong")
        expect(page.locator("#feedbackBox")).to_have_text("Correct Answer: " + key)
        click("#nextButton")
        page.reload(); ready()
        expect(page.locator("#resumeButton")).to_have_text("Resume exam")
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.locator("#quitSavedExamButton").evaluate("el => el.getBoundingClientRect().left > document.getElementById('resumeButton').getBoundingClientRect().right")
        page.screenshot(path=str(args.screenshots / "resume-phone.png"), full_page=True)
        click("#resumeButton")
        assert page.evaluate("active.index") == 1
        page.screenshot(path=str(args.screenshots / "exam-phone.png"), full_page=True)
        page.once("dialog", lambda dialog: dialog.dismiss())
        click("#quitExamButton")
        expect(page.locator("#quizView")).to_be_visible()
        page.once("dialog", lambda dialog: dialog.accept())
        click("#quitExamButton")
        expect(page.locator("#setupView")).to_be_visible()
        assert answers(first_id) == 1
        click("#startButton")
        second_id = page.evaluate("active.id")
        second_items = items(second_id)
        # 3A1 has enough questions in every chapter for two disjoint balanced exams.
        assert not ({q[1] for q in first_items} & {q[1] for q in second_items})
        page.set_viewport_size({"width": 1280, "height": 900})
        for index, (_, _, correct) in enumerate(second_items):
            if index % 4 == 0:
                letter = page.locator(f'.answer-button:not([data-letter="{correct}"])').first.get_attribute("data-letter")
            else:
                letter = correct
            click(f'.answer-button[data-letter="{letter}"]')
            if index < 99:
                click("#nextButton")
        expect(page.locator('[data-stat="Remaining"] strong')).to_have_text("0")
        expect(page.locator('[data-stat="% correct"] strong')).to_have_text("75%")
        assert answers(second_id) == 100
        expect(page.locator("#quitExamButton")).not_to_be_visible()
        click("#nextButton")
        expect(page.locator("#resultsView")).to_be_visible()
        assert page.locator("#chapterResults").evaluate("el => el.open")
        expect(page.locator("#showCorrectAnswers")).not_to_be_checked()
        expect(page.locator(".review-open")).to_have_count(25)
        expect(page.locator(".review-card")).to_have_count(0)
        click(".review-open >> nth=0")
        expect(page.locator(".review-card")).to_have_count(1)
        click(".review-open >> nth=1")
        expect(page.locator(".review-card")).to_have_count(1)
        page.locator("#showCorrectAnswers").check()
        expect(page.locator(".review-open")).to_have_count(100)
        page.screenshot(path=str(args.screenshots / "results.png"))
        for width in (375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(args.screenshots / "results-phone.png"))
        print("PASS: single-question delivery, locked grading, resume/quit, disjoint exams, 100 answers, results and mobile layouts", flush=True)

        # All earlier tests, including the stopped exam, remain on Progress.
        click("#homeButton")
        expect(page.locator("#resumeCard")).not_to_be_visible()
        click("#progressButton")
        expect(page.locator("#historyRows tr")).to_have_count(2)
        completed_row = page.locator(f'#historyRows tr[data-attempt="{second_id}"]')
        stopped_row = page.locator(f'#historyRows tr[data-attempt="{first_id}"]')
        expect(completed_row.locator('[data-label="% correct"]')).to_have_text("75%")
        expect(stopped_row.locator(".history-status")).to_have_text("Stopped")
        expect(stopped_row.locator('[data-label="Answered"]')).to_have_text("1 / 100")
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            completed_row.scroll_into_view_if_needed()
            assert completed_row.evaluate("e => e.getBoundingClientRect().left >= 0 && e.getBoundingClientRect().right <= innerWidth"), width
            page.locator(".test-history").screenshot(path=str(args.screenshots / f"test-history-{width}.png"))
        completed_row.get_by_role("button", name="View results", exact=True).click(); ready()
        expect(page.locator("#resultPercent")).to_have_text("75% correct")

        click("#changeSessionButton")
        click("#homeButton")
        choose("3", "3B2", "chapter", "3B2-ch13")
        chapter_id = page.evaluate("active.id")
        chapter_items = items(chapter_id)
        assert len(chapter_items) == 5
        page.locator("#autoAdvance").uncheck()
        expect(page.locator("#quitExamButton")).not_to_be_visible()
        for i, (_, _, correct) in enumerate(chapter_items):
            letter = correct if i else page.locator(f'.answer-button:not([data-letter="{correct}"])').first.get_attribute("data-letter")
            click(f'.answer-button[data-letter="{letter}"]')
            assert page.locator('.question-dot[aria-current="true"]').get_attribute("aria-label").startswith(f"Question {i+1},")
            click("#nextButton")
        expect(page.locator("#resultPercent")).to_have_text("80% correct")
        expect(page.locator(".review-open")).to_have_count(1)
        click("#newExamButton")
        expect(page.locator('[data-stat="Remaining"] strong')).to_have_text("5")
        assert answers(chapter_id) == 5
        assert page.evaluate("active.id") != chapter_id
        assert page.locator(".question-dot.unanswered").count() == 5
        print("PASS: fresh chapter attempts, sequential dots, missed-answer review and retained history", flush=True)

        click("#homeButton")
        click('.class-card[data-class="4"]')
        # Simulate a committed start whose response is lost; retry must reuse its key.
        def drop_start(route):
            route.fetch()
            route.abort()
        page.route("**/api/attempts/", drop_start, times=1)
        click("#startButton")
        expect(page.locator("#storageNotice")).to_be_visible()
        click("#startButton")
        retry_id = page.evaluate("active.id")
        retry_key = items(retry_id)[0][2]
        assert count_history(retry_id) == 300
        # Same for a committed answer: feedback must reconcile to the stored answer.
        def drop_answer(route):
            route.fetch()
            route.abort()
        page.route("**/answers/0/", drop_answer, times=1)
        click(f'.answer-button[data-letter="{retry_key}"]')
        expect(page.locator("#feedbackBox")).to_have_text("Correct")
        assert answers(retry_id) == 1
        click("#nextButton")
        # Competing first answers arrive on separate connections. Exactly one wins.
        cookie = "; ".join(f'{c["name"]}={c["value"]}' for c in context.cookies())
        csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
        letters = page.locator(".answer-button").evaluate_all("bs => bs.slice(0,2).map(b=>b.dataset.letter)")
        def post_answer(letter):
            request = Request(args.url + f"/api/attempts/{retry_id}/answers/1/", data=json.dumps({"answer": letter}).encode(), headers={"Content-Type": "application/json", "Cookie": cookie, "X-CSRFToken": csrf})
            try:
                with urlopen(request, timeout=25) as response:
                    return response.status
            except HTTPError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(post_answer, letters))
        assert sorted(statuses) == [200, 409], statuses
        assert answers(retry_id) == 2
        page.reload(); ready()
        # Reviewing either an old exam or a chapter must preserve the active exam.
        click("#progressButton")
        click('#progressBanks [data-class="3"]')
        expect(page.locator("#historyRows tr")).to_have_count(4)
        for old_id, percent in ((second_id, "75% correct"), (chapter_id, "80% correct")):
            page.locator(f'#historyRows tr[data-attempt="{old_id}"]').get_by_role("button", name="View results", exact=True).click(); ready()
            expect(page.locator("#resultPercent")).to_have_text(percent)
            assert page.evaluate("savedExam.id") == retry_id
            click("#progressButton")
        click("#homeButton")
        expect(page.locator("#resumeCard")).to_be_visible()
        click("#resumeButton")
        assert page.evaluate("active.id") == retry_id
        expect(page.locator('[data-stat="Remaining"] strong')).to_have_text("98")
        click("#homeButton")
        page.once("dialog", lambda dialog: dialog.accept())
        click("#quitSavedExamButton")
        page.reload(); ready()
        expect(page.locator("#resumeCard")).not_to_be_visible()
        print("PASS: lost-response recovery, idempotent starts, concurrent first-answer locking and saved-exam quit", flush=True)
        print("PASS: global Progress navigation, saved exam/chapter history, old results, phone layouts, and independent exam resume", flush=True)

        for url, payload, headers in payloads:
            def question_count(value):
                if isinstance(value, dict):
                    return sum((1 if k == "question" and isinstance(v, str) else question_count(v)) for k, v in value.items())
                if isinstance(value, list):
                    return sum(question_count(v) for v in value)
                return 0
            count = question_count(payload)
            assert count <= 1, url
            if not (url.endswith("/question/") or "/answers/" in url):
                assert count == 0, url
            assert "no-store" in headers.get("cache-control", ""), url
        assert not errors, errors
        print(f"PASS: {len(payloads)} API responses contain at most one question; no JavaScript errors", flush=True)
        context.close(); browser.close()


if __name__ == "__main__":
    main()
