#!/usr/bin/env python3
"""Progress UI checks against an isolated local test database/server."""
import argparse
from pathlib import Path
import sqlite3

from playwright.sync_api import expect, sync_playwright
from browser_accounts import login_for_browser


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--browser", default="/opt/microsoft/msedge/msedge")
    parser.add_argument("--screenshots", type=Path, default=Path("/tmp/steambank-progress-qa"))
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
    errors, reports = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.browser, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        def capture(response):
            if "/api/progress/" in response.url and response.ok:
                reports.append(response.json())
                assert "no-store" in response.headers["cache-control"]

        page.on("response", capture)

        def ready():
            page.wait_for_function("!busy")

        def click(selector):
            page.locator(selector).click()
            ready()

        def open_setup(class_id):
            click("#homeButton")
            expect(page.locator("#classView")).to_be_visible()
            click(f'.class-card[data-class="{class_id}"]')

        def chapter_setup():
            open_setup("3")
            page.locator('input[name="section"][value="3B2"]').check()
            page.locator('input[name="mode"][value="chapter"]').check()
            page.locator('input[name="chapter"][value="3B2-ch13"]').check()

        def open_progress(expected_known=None):
            click("#progressButton")
            expect(page.locator("#progressView")).to_be_visible()
            expect(page.locator("#setupView")).not_to_be_visible()
            expect(page.locator(".progress-section-toggle")).to_have_count(4)
            expect(page.locator('.progress-section-panel:not([hidden])')).to_have_count(0)
            expect(page.locator("#homeButton")).to_have_text("Question banks")
            if expected_known is not None:
                click("#progress-toggle-3B2")
                row = page.locator('tr[data-chapter="3B2-ch13"]')
                expect(row.locator('[data-metric="total"]')).to_have_text("5")
                expect(row.locator('[data-metric="understood"]')).to_have_text(str(expected_known))
                expect(row.locator('[data-metric="percent"]')).to_have_text(f"{expected_known * 20}%")
                assert row.locator('[role="progressbar"]').get_attribute("aria-valuenow") == str(expected_known)
                report = next(s for s in reports[-1]["sections"] if s["id"] == "3B2")
                assert report["understood"] == expected_known
                assert report["percent"] == round(100 * expected_known / report["total"], 1)
                fill = row.locator(".understanding-fill").evaluate("e => e.getBoundingClientRect().width / e.parentElement.getBoundingClientRect().width")
                assert abs(fill - expected_known / 5) < .01
            return page.locator('tr[data-chapter="3B2-ch13"]')

        def attempt_items():
            attempt_id = page.evaluate("active.id").replace("-", "")
            return db.execute("SELECT i.position, q.id, q.correct_answer FROM quiz_attemptitem i JOIN quiz_question q ON q.id=i.question_id WHERE i.attempt_id=? ORDER BY i.position", (attempt_id,)).fetchall()

        login_for_browser(page, args.url, args.database); ready()
        click('.class-card[data-class="3"]')
        page.locator('input[name="section"][value="3B2"]').check()
        page.locator('input[name="mode"][value="chapter"]').check()
        page.locator('input[name="chapter"][value="3B2-ch13"]').check()
        open_progress()
        assert all(s["understood"] == 0 and s["notTried"] == s["total"] for s in reports[-1]["sections"])
        click("#progress-toggle-3A1")
        expect(page.locator("#progress-table-3A1")).to_be_visible()
        click("#progress-toggle-3A1")
        expect(page.locator("#progress-table-3A1")).not_to_be_visible()
        page.locator("#progress-toggle-3B2").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#progress-toggle-3B2")).to_have_attribute("aria-expanded", "true")
        page.keyboard.press("Space")
        expect(page.locator("#progress-toggle-3B2")).to_have_attribute("aria-expanded", "false")
        page.screenshot(path=str(args.screenshots / "sections-desktop.png"), full_page=True)
        chapter_setup()
        click("#startButton")
        page.locator("#autoAdvance").uncheck()
        first_items = attempt_items()
        missed_id = first_items[0][1]
        for pos, _, correct in first_items:
            letter = page.locator(f'.answer-button:not([data-letter="{correct}"])').first.get_attribute("data-letter") if pos == 0 else correct
            click(f'.answer-button[data-letter="{letter}"]')
            click("#nextButton")
        expect(page.locator("#resultsView")).to_be_visible()
        open_setup("3")
        row = open_progress(4)
        expect(row.locator(".understanding-detail")).to_have_text("1 need practice · 0 not tried")
        page.locator("#progress-toggle-3B2").scroll_into_view_if_needed()
        page.screenshot(path=str(args.screenshots / "chapters-desktop.png"))
        row.screenshot(path=str(args.screenshots / "chapter-row-desktop.png"))
        for width in (375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            row.scroll_into_view_if_needed()
            assert row.evaluate("e => e.getBoundingClientRect().left >= 0 && e.getBoundingClientRect().right <= innerWidth"), width
            for cell in row.locator("td").all():
                expect(cell).to_be_visible()
            page.screenshot(path=str(args.screenshots / f"chapters-phone-{width}.png"))
        click("#progress-toggle-3B2")
        expect(page.locator("#progress-table-3B2")).not_to_be_visible()
        page.screenshot(path=str(args.screenshots / "sections-phone.png"), full_page=True)
        print("PASS: collapsed sections, keyboard/click toggles, weighted totals, chapter bars, mobile tables and question-bank navigation", flush=True)

        page.set_viewport_size({"width": 1280, "height": 1000})
        # Same question across fresh practice attempts: one recovery success is
        # insufficient, two qualify; any later wrong answer resets understanding.
        for correct_answer, known in [(True, 4), (True, 5), (False, 4), (True, 4), (True, 5)]:
            chapter_setup()
            click("#startButton")
            items = attempt_items()
            position, _, key = next(item for item in items if item[1] == missed_id)
            click(f".question-dot >> nth={position}")
            letter = key if correct_answer else page.locator(f'.answer-button:not([data-letter="{key}"])').first.get_attribute("data-letter")
            click(f'.answer-button[data-letter="{letter}"]')
            open_setup("3")
            open_progress(known)
        page.reload(); ready()
        click('.class-card[data-class="3"]')
        open_progress(5)
        other = browser.new_context()
        other_page = other.new_page()
        login_for_browser(other_page, args.url, args.database)
        other_page.wait_for_function("!busy")
        other_page.locator('.class-card[data-class="3"]').click()
        other_page.wait_for_function("!busy")
        with other_page.expect_response("**/api/progress/3/") as response:
            other_page.locator("#progressButton").click()
        assert all(s["understood"] == 0 for s in response.value.json()["sections"])
        other.close()
        print("PASS: immediate updates from accepted answers, two-answer recovery, later-error reset, persistence and learner isolation", flush=True)

        open_setup("4")
        click("#progressButton")
        expect(page.locator(".progress-section-toggle")).to_have_count(2)
        click("#progress-toggle-4A")
        expect(page.locator("#progress-table-4A tbody tr")).to_have_count(1)
        expect(page.locator("#progress-table-4A .understanding-chapter")).to_have_text("All questions")
        open_setup("4")
        click("#startButton")
        click(".answer-button >> nth=0")
        saved_id = page.evaluate("active.id")
        open_setup("4"); click("#progressButton"); click("#homeButton")
        expect(page.locator("#resumeCard")).to_be_visible()
        click("#resumeButton")
        assert page.evaluate("active.id") == saved_id
        expect(page.locator('[data-stat="Remaining"] strong')).to_have_text("99")
        page.once("dialog", lambda d: d.accept())
        click("#quitExamButton"); click("#homeButton")
        click('.class-card[data-class="2"]'); click("#progressButton")
        expect(page.locator(".progress-section-toggle")).to_have_count(6)
        assert not errors, errors
        for report in reports:
            assert not any(key in str(report) for key in ("correctAnswer", "choices", "fingerprint", "source_id"))
        print("PASS: all class sections, Fourth Class totals, preserved exam resume, metadata-only reports and no JavaScript errors", flush=True)
        context.close(); browser.close()


if __name__ == "__main__":
    main()
