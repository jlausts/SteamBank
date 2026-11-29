"""Verified fixtures for browser regressions; refuses the normal app database."""
import json
import os
from pathlib import Path
import subprocess


def login_for_browser(page, url, database, *, full_access=True):
    root = Path(__file__).resolve().parents[2]
    database = Path(database).resolve()
    if not database.exists() or database == (root / "db.sqlite3").resolve():
        raise ValueError("Browser checks require an existing, separate QA database.")
    script = """
import json, django, secrets
django.setup()
from quiz.tests.helpers import verified_user, grant_sections
password = secrets.token_urlsafe(24)
user = verified_user(password=password)
print(json.dumps({'email': user.email, 'password': password}))
"""
    if full_access:
        script += "\ngrant_sections(user)\n"
    result = subprocess.run(
        [str(root / ".venv/bin/python"), "-c", script], cwd=root,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", "STEAMBANK_DB": str(database)},
        capture_output=True, text=True, check=True,
    )
    account = json.loads(result.stdout)
    page.goto(url.rstrip("/") + "/accounts/login/")
    page.locator('[name="login"]').fill(account["email"])
    page.locator('[name="password"]').fill(account["password"])
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.wait_for_url(url.rstrip("/") + "/")
    return account
