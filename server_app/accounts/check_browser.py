#!/usr/bin/env python3
"""Real email-account UI checks against a console-mail QA server and isolated DB."""
import argparse
from pathlib import Path
import re
import sqlite3
import uuid
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--mail-log", type=Path, required=True)
    parser.add_argument("--browser", default="/opt/microsoft/msedge/msedge")
    parser.add_argument("--screenshots", type=Path, default=Path("/tmp/steambank-login-qa"))
    args = parser.parse_args()
    if args.database.resolve() == Path(__file__).resolve().parents[1] / "db.sqlite3":
        raise ValueError("Use an isolated QA database, never the normal app database.")
    args.screenshots.mkdir(parents=True, exist_ok=True)
    email = f"browser-{uuid.uuid4().hex}@example.com"
    password = "Study-this-boiler-846!"
    db = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)

    def mail_link(fragment, offset):
        content = args.mail_log.read_text()[offset:]
        links = [link for link in re.findall(r"https?://[^\s<>]+", content) if fragment in link]
        assert links, "Expected console email link"
        return args.url + urlsplit(links[-1]).path

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser, headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url)
        expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
        assert page.request.get(args.url + "/api/bootstrap/").status == 401
        expect(page.locator(".provider-list, .auth-divider")).to_have_count(0)
        assert page.locator('[name="login"]').evaluate("e => getComputedStyle(e).userSelect") != "none"
        page.screenshot(path=str(args.screenshots / "login-desktop.png"), full_page=True)
        page.set_viewport_size({"width": 320, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(args.screenshots / "login-phone.png"), full_page=True)
        page.get_by_role("link", name="Create an account", exact=True).click()
        expect(page.locator(".provider-list, .auth-divider")).to_have_count(0)
        page.locator('[name="email"]').fill(email)
        page.locator('[name="password1"]').fill(password)
        page.locator('[name="password2"]').fill(password)
        offset = len(args.mail_log.read_text())
        page.get_by_role("button", name="Create account", exact=True).click()
        expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
        expect(page.get_by_text("Local testing:", exact=False)).to_be_visible()
        assert page.request.get(args.url + "/api/bootstrap/").status == 401
        page.goto(mail_link("/accounts/confirm-email/", offset))
        page.get_by_role("button", name="Verify email").click()
        expect(page.locator(".class-card")).to_have_count(3)
        page.wait_for_function("!busy")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.request.get(args.url + "/api/bootstrap/").json()["plan"]["ownedCount"] == 0
        page.goto(args.url + "/plans/4A/checkout/")
        page.locator('[name="code"]').fill("free")
        page.get_by_role("button", name="Apply code", exact=True).click()
        expect(page.get_by_role("heading", name="Full question bank unlocked")).to_be_visible()
        page.goto(args.url)
        page.wait_for_function("!busy")
        page.locator('.class-card[data-class="4"]').click()
        page.wait_for_function("!busy")
        page.locator("#startButton").click()
        page.wait_for_function("!busy")
        attempt_id = page.evaluate("active.id")
        page.locator(".answer-button").first.click()
        page.wait_for_function("!busy")
        expect(page.locator('[data-stat="Remaining"] strong')).to_have_text("99")
        page.get_by_role("link", name="Your account").click()
        page.get_by_role("button", name="Sign out", exact=True).click()
        expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
        assert page.request.get(args.url + "/api/bootstrap/").status == 401

        # A fresh browser session recovers this same learner and exam by account.
        other = browser.new_context(viewport={"width": 1000, "height": 900})
        second = other.new_page()
        second.goto(args.url + "/accounts/login/")
        second.locator('[name="login"]').fill(email)
        second.locator('[name="password"]').fill(password)
        second.get_by_role("button", name="Sign in", exact=True).click()
        expect(second.locator("#resumeButton")).to_be_visible()
        second.locator("#resumeButton").click()
        second.wait_for_function("!busy")
        assert second.evaluate("active.id") == attempt_id
        expect(second.locator('[data-stat="Remaining"] strong')).to_have_text("99")
        expect(second.locator(".answer-button").first).to_be_disabled()
        second.get_by_role("link", name="Your account").click()
        expect(second.get_by_text(email, exact=True).first).to_be_visible()
        expect(second.get_by_role("link", name="Sign-in services", exact=True)).to_have_count(0)
        second.get_by_role("link", name="Change password", exact=True).click()
        second.locator('[name="oldpassword"]').fill(password)
        changed_password = "Changed-study-passphrase-638!"
        second.locator('[name="password1"]').fill(changed_password)
        second.locator('[name="password2"]').fill(changed_password)
        second.get_by_role("button", name="Change Password", exact=True).click()
        expect(second.get_by_text("Password successfully changed.", exact=True)).to_be_visible()
        assert second.evaluate("document.documentElement.scrollWidth <= innerWidth")
        second.get_by_role("link", name="Your account", exact=True).click()
        second.get_by_role("button", name="Sign out", exact=True).click()
        expect(second.get_by_role("heading", name="Welcome back")).to_be_visible()

        # Reset through the actual form and console email, then log in with the new password.
        page.goto(args.url + "/accounts/password/reset/")
        page.locator('[name="email"]').fill(email)
        offset = len(args.mail_log.read_text())
        page.get_by_role("button", name="Send reset link").click()
        expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
        page.goto(mail_link("/accounts/password/reset/key/", offset))
        password = "Another-study-passphrase-927!"
        page.locator('[name="password1"]').fill(password)
        page.locator('[name="password2"]').fill(password)
        page.get_by_role("button", name="Change Password", exact=True).click()
        page.goto(args.url + "/accounts/login/")
        page.locator('[name="login"]').fill(email)
        page.locator('[name="password"]').fill(password)
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.locator("#resumeButton")).to_be_visible()
        user_id = db.execute("SELECT id FROM auth_user WHERE email=?", (email,)).fetchone()[0]
        assert db.execute("SELECT count(*) FROM quiz_learner WHERE user_id=?", (user_id,)).fetchone()[0] == 1

        # Account settings contain only password, sign-out, and deletion actions.
        page.get_by_role("link", name="Your account").click()
        expect(page.get_by_role("heading", name="Your account", exact=True)).to_be_visible()
        expect(page.locator(".account-actions a, .account-actions button")).to_have_count(3)
        expect(page.get_by_role("link", name="Upgrade plan", exact=True)).to_have_count(0)
        expect(page.get_by_role("link", name="Change password", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Sign out", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="Delete account", exact=True)).to_be_visible()
        expect(page.locator('input:not([type="hidden"])')).to_have_count(0)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.screenshot(path=str(args.screenshots / "account-settings-desktop.png"), full_page=True)
        page.set_viewport_size({"width": 320, "height": 780})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(args.screenshots / "account-settings-phone.png"), full_page=True)

        # Cancel and incorrect passwords retain the learner's existing exam.
        page.get_by_role("link", name="Delete account", exact=True).click()
        expect(page.get_by_role("heading", name="Delete account?", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(args.screenshots / "account-delete-phone.png"), full_page=True)
        page.get_by_role("link", name="Cancel", exact=True).click()
        saved = page.request.get(args.url + "/api/bootstrap/").json()["savedExam"]
        assert saved["id"] == attempt_id and saved["remaining"] == 99
        page.get_by_role("link", name="Delete account", exact=True).click()
        page.get_by_label("Current password:", exact=True).fill("incorrect-password")
        page.get_by_role("button", name="Delete account", exact=True).click()
        expect(page.get_by_text("Your password is incorrect.", exact=True)).to_be_visible()
        assert db.execute("SELECT count(*) FROM auth_user WHERE id=?", (user_id,)).fetchone()[0] == 1

        # An already signed-in second browser loses access after final deletion.
        second.goto(args.url + "/accounts/login/")
        second.locator('[name="login"]').fill(email)
        second.locator('[name="password"]').fill(password)
        second.get_by_role("button", name="Sign in", exact=True).click()
        expect(second.locator("#resumeButton")).to_be_visible()
        learner_id = db.execute("SELECT id FROM quiz_learner WHERE user_id=?", (user_id,)).fetchone()[0]
        question_count = db.execute("SELECT count(*) FROM quiz_question").fetchone()[0]
        page.get_by_label("Current password:", exact=True).fill(password)
        page.get_by_role("button", name="Delete account", exact=True).click()
        expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
        expect(page.get_by_text("Your account and saved progress have been deleted.", exact=True)).to_be_visible()
        assert db.execute("SELECT count(*) FROM auth_user WHERE id=?", (user_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM account_emailaddress WHERE user_id=?", (user_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM quiz_learner WHERE id=?", (learner_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM quiz_attempt WHERE learner_id=?", (learner_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM quiz_questionhistory WHERE learner_id=?", (learner_id,)).fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM quiz_question").fetchone()[0] == question_count
        assert page.request.get(args.url + "/api/bootstrap/").status == 401
        assert second.request.get(args.url + "/api/bootstrap/").status == 401
        assert not errors, errors
        other.close()
        context.close()
        browser.close()
    db.close()
    print("PASS: signup/verification, free-code upgrade, phone layouts, logout, cross-browser progress, password change/reset, account actions, and confirmed account deletion")


if __name__ == "__main__":
    main()
