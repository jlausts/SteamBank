# SteamBank local server

This is the next development stage: Django with a SQLite database, retaining the
existing quiz design. The offline version in `../new_tests/` remains available.
The original question files and legacy import sources stay in the parent project.

## Run locally

From the SteamBank project directory:

```sh
sh run.sh
```

Open **http://127.0.0.1:8000/**. Keep the terminal running; Ctrl+C stops the server.
Use the same address consistently: `localhost` and `127.0.0.1` have different
browser cookies. You can also run `sh server_app/run.sh`, or `sh run.sh` from inside
`server_app/`.

The first run creates `server_app/.venv`, downloads the packages listed in
`server_app/requirements.txt`, applies migrations, imports the question bank, and
starts the local server. Later runs reuse that environment. Pip checks the
requirements each time and downloads only missing packages or versions needed
after a requirements change; a fully installed, unchanged environment works
offline. There is no need to activate the environment or install packages manually.

Install Python 3.11+ with `venv`/pip support before running the script. On
Debian/Ubuntu, install `python3-venv` if creating the environment fails. Internet
access is needed for the first dependency installation and dependency changes.
Question imports use local files. The virtual environment is ignored by Git and
is recreated on each new machine; do not copy it between machines.

The database is `server_app/db.sqlite3`. It survives restarts and reimports.
The generated `.local-secret` keeps session signing stable. Both are ignored by
Git; back up the database before changing or deleting it. Do not serve this folder
with a generic file server. Django serves only the app and registered static assets.

For normal edits after setup, run without repeating the import:

```sh
cd server_app
.venv/bin/python manage.py runserver 127.0.0.1:8000
```

That command reloads Python changes automatically. Refresh the browser after
changing HTML, CSS, or JavaScript. `run.sh` disables automatic reload to keep its
startup straightforward; restart it after Python changes.

### Test through a Cloudflare tunnel

With SteamBank running, start the tunnel in a second terminal:

```sh
cloudflared tunnel --url http://127.0.0.1:8000
```

Use the HTTPS address printed by that command. In `server_app/.env`, add or
update these settings, replacing `YOUR-TUNNEL` with the actual hostname:

```dotenv
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,[::1],YOUR-TUNNEL.trycloudflare.com
DJANGO_TRUST_PROXY_HTTPS=true
ACCOUNT_DEFAULT_HTTP_PROTOCOL=https
DJANGO_SECURE_COOKIES=true
STEAMBANK_PUBLIC_URL=https://YOUR-TUNNEL.trycloudflare.com
```

Restart SteamBank with `sh run.sh`, leaving the tunnel running, then open its
HTTPS address. Keep both terminals running. The allowed hostname fixes Django's
400 response; the proxy setting lets sign-in recognize the public HTTPS origin.
Keep Django bound to `127.0.0.1` so external requests pass through Cloudflare,
which [overwrites `X-Forwarded-Proto`](https://developers.cloudflare.com/fundamentals/reference/http-headers/#x-forwarded-proto).

[Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)
are temporary previews. Each new tunnel gets a new hostname: replace the old one
in `DJANGO_ALLOWED_HOSTS` and `STEAMBANK_PUBLIC_URL`, then restart SteamBank.
For ordinary local HTTP use again, set `DJANGO_TRUST_PROXY_HTTPS=false`,
`DJANGO_SECURE_COOKIES=false`, `ACCOUNT_DEFAULT_HTTP_PROTOCOL=http`, and
`STEAMBANK_PUBLIC_URL=http://127.0.0.1:8000`.

## Sign in and create an account

The home page now opens **Sign in**. Create an email/password account, verify the
email, then start studying. **Forgot your password?** sends a password-reset link.
**Account** opens **Change password**, **Sign out**, and **Delete
account**. **Sign out** ends the current browser
session. Passwords are hashed by Django. All quiz
pages and API endpoints require a signed-in account with a verified email.

The study-page header has **Your progress** and **Account**, plus **Question banks**
when viewing another screen. Question banks returns to the bank chooser while retaining saved exams;
sign-out is available on the Account page.

Each account uses the **email address chosen at signup**. Email additions and
changes are disabled, including the old email-settings POST actions and previously
issued replacement verification links. Initial signup verification still works.

**Delete account** opens a confirmation page and requires the current password.
Submitting it permanently removes that account, its learner record, saved exams,
answers, and question history in one transaction. Other accounts and the shared
question bank are retained. The user is signed out and existing sessions on other
devices lose access. Opening the page or cancelling does not delete anything.

With the default console email backend, email goes to the **terminal running the server**.
After signup, copy the verification URL from that terminal into the same browser
and press **Verify email**. Password-reset links appear there too. The first account
does not get administrator privileges, and there is no shared/default login.

### Sending verification emails with Gmail

Put real credentials in **`server_app/.env`**, which is ignored by Git, rather
than in `.env.example` or Python source files. Enable 2-Step Verification on the
sending Google account and create a **SteamBank App Password** using
[Google's App Password instructions](https://support.google.com/accounts/answer/185833).
Use that generated password for SMTP authentication.

For Gmail, use the following settings, replacing the address and App Password:

```dotenv
EMAIL_HOST_USER=your-steambank-address@gmail.com
EMAIL_HOST_PASSWORD=your-app-password-without-spaces
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
DEFAULT_FROM_EMAIL="SteamBank <${EMAIL_HOST_USER}>"
STEAMBANK_SOCIAL_LOGIN_ENABLED=false
```

Keep `EMAIL_HOST_USER` before `DEFAULT_FROM_EMAIL`: the `.env` loader fills in
the sender automatically from that address. These use
[Google's SMTP settings](https://support.google.com/mail/answer/7104828).
Save the file and restart `sh run.sh`. Signup verification and password-reset
messages then use this inbox as their sender. Replies can reach the same inbox
you use for feedback and support. Keep the App Password in your local `.env`.

To check delivery, create a test account through the signup page and check its
inbox/spam folder. During local development, open the verification link on the
machine running SteamBank: a `127.0.0.1` link points to whichever device opens it.
The app still offers email/password sign-in only; using Gmail to send mail does
not enable Google sign-in.

### Optional sign-in services for later

The app currently uses **email/password only**. Google, Microsoft, and Apple
buttons, separators, and account-connection navigation are hidden, and their
sign-in/callback routes are disabled. Existing credentials are not loaded while
`STEAMBANK_SOCIAL_LOGIN_ENABLED=false` (the default). The integration and setup
notes below are retained for later; no provider setup is needed now.

To bring these sign-in options back:

1. Copy `.env.example` to `.env` inside `server_app/` (leave an existing `.env` intact).
2. Register the provider applications below and fill in their credentials.
3. Set `STEAMBANK_SOCIAL_LOGIN_ENABLED=true` and restart `sh run.sh`.

Once enabled, each provider button becomes usable when its credentials are
configured. **Account → Sign-in services** also returns. Credentials are read
on startup; `.env` is ignored by Git.

For **Google**, create an OAuth **Web application** in
[Google's developer console](https://console.cloud.google.com/), configure its
consent screen/test users, and set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
Register `http://127.0.0.1:8000/accounts/google/login/callback/` as an authorized
redirect URI. See the [allauth Google setup](https://docs.allauth.org/en/latest/socialaccount/providers/google.html).

For **Microsoft**, register a Web application in the
[Microsoft Entra admin center](https://entra.microsoft.com/) supporting both
organization and personal Microsoft accounts. Set `MICROSOFT_CLIENT_ID` to the
Application (client) ID and `MICROSOFT_CLIENT_SECRET` to the secret **value**, not
its ID. Keep `MICROSOFT_TENANT=common` for both account types. The provider requests
the delegated `User.Read` permission. Its redirect URI is
`http://127.0.0.1:8000/accounts/microsoft/login/callback/`.
Microsoft's portal may require adding an HTTP `127.0.0.1` URI through the application
manifest. Alternatively, register `http://localhost:8000/accounts/microsoft/login/callback/`
and open SteamBank at `http://localhost:8000/` for that flow. Follow
[Microsoft's loopback URI guidance](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url#localhost-exceptions).

### Sign in with Apple

In your Apple Developer account, configure an eligible primary App ID with Sign in
with Apple, associate a **Services ID** for this website, and create a Sign in with
Apple private key. Follow [Apple's web setup requirements](https://developer.apple.com/help/account/capabilities/configure-sign-in-with-apple-for-the-web).
Set these values in `server_app/.env`:

| Variable | Value |
| --- | --- |
| `APPLE_CLIENT_ID` | The website's Services ID, not a native app Bundle ID. |
| `APPLE_TEAM_ID` | Your Apple Developer Team ID. |
| `APPLE_KEY_ID` | The ID of the Sign in with Apple key. |
| `APPLE_PRIVATE_KEY_PATH` | Path to the downloaded `.p8` private key. |

The path can be absolute, start with `~/`, or be relative to `server_app/`. Store
the key outside the repository when possible, for example under
`~/.config/steambank/`. `.p8` files are also ignored by Git. The server loads the
key on startup and generates Apple's signed client secret; no manually renewed
client-secret string is needed. Missing fields leave the button disabled; an
unreadable or invalid configured key produces a startup error.

Register this **return URL** for your Services ID, replacing `YOUR-DOMAIN`:

```text
https://YOUR-DOMAIN/accounts/apple/login/callback/
```

Apple requires HTTPS and a domain name; `localhost` and IP-address callbacks are
not accepted. Live testing therefore needs a registered HTTPS development domain
or HTTPS tunnel, with the app opened at that same address. See
[Apple's authorization requirements](https://developer.apple.com/documentation/signinwithapplerestapi/request-an-authorization-to-the-sign-in-with-apple-server.).
Set `DJANGO_ALLOWED_HOSTS` to include that host, `ACCOUNT_DEFAULT_HTTP_PROTOCOL=https`,
and `DJANGO_SECURE_COOKIES=true`. HTTPS must be configured at the server/proxy;
these settings do not create a tunnel or enable TLS themselves. A proxy must also
pass the public host correctly. If it strips incoming `X-Forwarded-Proto` and sets
that header itself, set `DJANGO_TRUST_PROXY_HTTPS=true` so Django recognizes HTTPS.
Keep that option false for direct connections. Keep local email testing on the
ordinary loopback URL until this is configured.

The callback uses allauth's Apple POST/redirect handling so the ordinary session
cookie can remain `SameSite=Lax`. Hide My Email relay addresses are accepted when
verified by Apple. Before sending real email to relay addresses, register your
outbound email sources with [Apple's Private Email Relay service](https://developer.apple.com/documentation/signinwithapple/configuring-your-environment-for-sign-in-with-apple).
See also the [allauth Apple configuration](https://docs.allauth.org/en/latest/socialaccount/providers/apple.html).

### Connecting accounts and sending email

Use the same hostname when starting and completing sign-in. If using `localhost`
for Google too, register its matching callback as well. Production callbacks must
use your actual HTTPS domain. Configure credentials in `.env` only; do not also
create duplicate SocialApp entries in Django admin. Provider credentials stay on
the server, and provider tokens are not saved in the SocialToken table.

Google's or Apple's verified email can complete signup immediately. Microsoft or another
provider without verified-email evidence requires SteamBank's email confirmation.
If you already have an email account, sign in first and use **Account → Sign-in
services** to connect Google, Microsoft, or Apple. Matching email addresses alone do not
silently link accounts. You can set a password on a provider-created account too.

For real email delivery, change `EMAIL_BACKEND` to
`django.core.mail.backends.smtp.EmailBackend` in `.env`, fill in the SMTP host,
port, credentials, TLS/SSL settings, and set `DEFAULT_FROM_EMAIL` to a sender
approved by your mail service. Use either TLS or SSL, not both. Restart the server.
Local email account flows work without provider credentials; live provider login
must also be tested after those credentials are supplied.

## What changed

- The initial HTML and JavaScript contain no question bank or answer keys.
  Class/section/chapter selection loads names and counts only.
- The server generates and retains each exam's question order. Question requests
  return exactly one prompt and its choices. The dots contain position/status
  metadata, not the other prompts or keys. No question prefetching is used.
- Answers are graded on the server. The correct letter is released only after
  that question has an accepted answer. Reopening an answered dot shows its saved
  feedback; changing an answer is rejected by the server as well as the interface.
- Results retain chapter scores and the unchecked **Show correct answers** option.
  The review list opens one question at a time rather than downloading all exam
  questions. Closing or opening another item removes the prior review content.
- Text selection, highlighting, ordinary copy, drag and context-menu actions are
  disabled for question/answer/review content. Keyboard answering and controls
  remain usable. These restrictions discourage casual copying; they cannot prevent
  developer tools, network inspection, screenshots, OCR, or automated requests.

## Learners and saved answers

Each verified account owns a learner. Signing in on another browser/computer
recovers the same saved exams, answers, understanding, and question rotation.
The HttpOnly session cookie identifies the signed-in user; the server resolves
that user's learner and never trusts a supplied learner ID as authority.

Existing anonymous browser history is attached on the first verified sign-in in
that browser. If the account already has history, the old answers are retained and
rotation counts are combined. If both have an active exam, the account's current
exam stays resumable and the older browser exam is closed with its answers kept.
History belonging to another account cannot be claimed. Use your existing browser
and address for this first sign-in: clearing its cookies first loses that link.
Old unclaimed history remains in the database. Sign-out clears the browser session;
the next person signing in gets their own history.

Every accepted answer has an immutable question-version reference, attempt and
position, selected letter, server-graded correctness, and submission time. The
related attempt identifies the learner, class/section, exam or chapter practice;
the question identifies its chapter. A unique database constraint permits one
answer per occurrence. Duplicate identical requests return the existing result;
conflicting answers are rejected. Starting requests also use idempotency keys,
so retrying a lost response cannot create multiple exams.

**Quit exam** closes the current attempt and removes Resume. It now keeps its
answers and question history in the database. Fresh chapter attempts also preserve
earlier answers. The earlier offline browser history is not automatically imported.
The **Your progress** button in the header opens understanding progress and saved
test history. It works from every study screen, including the bank chooser. Choose
a class using the buttons on the progress page.

## Understanding progress

Each exam section starts as a collapsed button showing its overall red/green bar,
understood count, total questions, and percentage. Select it to reveal the chapter
table; select it again to hide it. Multiple sections can be expanded.

Each chapter has its own bar, total questions, total understood, and percentage.
Green means understood. Red means not yet understood, including questions not
tried; the table lists needs-practice and not-tried counts separately. Fourth Class
shows one **All questions** row per section because its banks have no chapter divisions.

Chapter selection also marks the lowest-understanding chapters in the selected
section with a small red percentage and **Least understood** on the right of the
button. Exact ratios determine the ranking; all tied lowest chapters are marked.
The hints refresh on returning to setup, retain chapter order and selection, and
are hidden when every chapter is fully understood or progress cannot be loaded.

Understanding is evaluated separately for each learner and question version:

- Correct on the first accepted answer: understood immediately.
- Any wrong answer, including after previously being understood: needs practice,
  with the correct streak reset to zero.
- After a wrong answer: two consecutive correct answers to that same question
  are required to become understood again. An intervening wrong answer resets
  that streak. Answers to other questions do not affect it.
- Never answered: not tried. Merely reserving or opening a question does not count.

The report replays accepted answers in timestamp/ID order across exams and chapter
attempts, including quit attempts. Existing answers count immediately, and duplicate
network requests or dot reviews do not add evidence. No history migration is needed.
Only current question versions appear in totals; a changed question version starts
untried while its older answer records remain available. Separate source questions
are tracked independently even if their content fingerprints match.

Percent understood is understood divided by all current questions, including
practice-only questions. Section percentages use summed chapter counts, not an
average of chapter percentages. This differs from exam accuracy, which divides
correct answers by answers submitted. Progress is refreshed on every visit.
Spaced-review scheduling and more advanced mastery models remain later work.

### Saved test results

**Test history** on the progress page lists every exam and chapter attempt, newest
first, including completed, stopped, and unfinished tests. Each row shows its start
date, section/chapter, status, questions answered out of the total, correct answers,
and percentage correct. Percentages use answered questions; an unanswered test has
no score yet. This lets learners compare their results over time without treating
partially answered tests as completed exams.

**View results** opens any completed test's original score, chapter breakdown, and
answer review. **Resume exam** is available for the current unfinished exam. Starting
a fresh test or reviewing an old one does not overwrite previous scores or change
which exam can be resumed. Completed exams no longer appear as a results card on
the bank chooser or setup page.

History loads 20 tests at a time; **Show older tests** retrieves earlier records.
There is no history retention limit. Existing attempts appear automatically, with
no migration or reset. Question versions and accepted answers stay in the database,
so later practice and question-bank edits do not recalculate old test scores.
The explicit **Delete account** action still removes that person's history.

## Avoiding repeated exam questions

Selection is independent for each learner and works across server restarts:

1. Keep a roughly equal number from each chapter, using all available questions
   from short chapters and redistributing the remaining places.
2. Within that mix, prefer content never used by this learner. At the boundary
   between chapter allocations, give extra places to chapters with fresher choices.
3. Prefer the fewest actual displays, then the fewest prior allocations/practice
   uses, then the oldest display/use. Randomize ties and question order within
   each chapter. An allocated but unopened question still outranks a seen question.
4. Group the final questions in chapter order and never include duplicate content
   within one exam, even when that content has multiple source IDs.

An exam **reserves all 100 questions when created**, including questions not yet
opened. This makes successive bundles rotate even if the learner quits early.
Quitting does not reset the rotation. Once fresh bundles run short, their unopened
questions are preferred over content actually seen. Chapter practice contributes to the history
when a question is actually opened, once per question occurrence. Separate
`first_shown_at`, `times_shown`, and `last_shown_at` values distinguish reservation
from display; reviewing the same dot does not inflate them.

Repeat minimization is subject to the balanced chapter mix. For example, a chapter
with only five available questions must repeat before larger chapters are exhausted.
New content starts with no history. Content fingerprints include prompt, choices,
and key, so a changed question is treated as new content.

## Importing question changes

```sh
cd server_app
.venv/bin/python manage.py import_questions
```

This uses the existing, verified `scripts/build_all_quizzes.py::collect_catalog`
importer. It imports 7,099 current questions and excludes the same 21 missing-diagram
questions from random exams. Reimport is idempotent. Removed/changed versions are
retired from future selection, not deleted; attempts keep the exact text, choices,
and answer key they originally used. Section/chapter display names are catalog
metadata and are not versioned separately.

The 4th-Class importer reads the original text files directly. The existing 2nd-
and 3rd-Class importer still depends on `old_html/` (and 2nd-Class text for diagram
recovery). General text edits in those banks need the future parser migration
described in the parent README. No original sources were deleted or rewritten.

## Database and API layout

| Table/model | Stores |
| --- | --- |
| Django `User`, allauth `EmailAddress` / `SocialAccount` | Account, verified email, and connected provider identity. |
| `Learner` | Account-owned study history; nullable user only for legacy browser records. |
| `Bank`, `Section`, `Chapter` | Catalog structure and ordering. |
| `Question` | Versioned prompt, choices, key, eligibility and content fingerprint. |
| `Attempt` | Owner, mode, section/chapter, status, cursor, dates and start key. |
| `AttemptItem` | Exact question version, exam position and first display time. |
| `Answer` | One accepted graded answer per attempt item, with timestamp. |
| `QuestionHistory` | Per-learner content allocation/display counts and dates. |

| Endpoint | Result |
| --- | --- |
| `GET /api/bootstrap/` | Catalog metadata and the current unfinished exam, if any. |
| `GET /api/progress/<class_id>/` | Current learner's section/chapter understanding counts and percentages; no question content. |
| `GET /api/attempt-history/<class_id>/` | Saved test summaries for the current learner; 20 per page, with `?before=<nextBefore>` for earlier tests. No question content. |
| `POST /api/attempts/` | Create an exam or chapter attempt; metadata only. |
| `GET /api/attempts/<id>/` | Saved cursor, counts and dot/chapter status. |
| `POST /api/attempts/<id>/question/` | One question at the supplied `position`; records first display/cursor. |
| `POST /api/attempts/<id>/answers/<position>/` | Accept one `answer` letter and return that question's feedback. |
| `POST /api/attempts/<id>/quit/` | Close the attempt while retaining history. |
| `GET /api/attempts/<id>/results/` | Completed scores and review metadata; no question text or keys. |

All API requests require a verified account session. All mutations require a
CSRF token. Attempts are checked against their owner, answers require a previously
displayed question in that attempt, and API responses use `Cache-Control: no-store`.
SQLite uses immediate write transactions; learner row locks provide the equivalent
serialization when a PostgreSQL configuration is added. The unique answer constraint
is the final safeguard against simultaneous submissions.

To inspect history through Django's read-only admin pages, create your own admin:

```sh
cd server_app
.venv/bin/python manage.py createsuperuser
```

Supply a real email when creating the superuser, then visit `/admin/`. Admin login
uses the same email sign-in and verification flow. No administrator account or
default password is supplied. Learner accounts do not have admin access.

## Explore the database in a notebook

Open [explore_db.ipynb](explore_db.ipynb) and select `server_app/.venv/bin/python`
as its Python kernel, then choose **Run All**. The notebook includes table counts,
catalog/chapter listings, learners, attempts, accepted answers, chapter accuracy,
question search and details, exposure history, exam overlap, and editable SQL.
Use the settings in its first code cell to filter by learner, section, or attempt.

Notebook dependencies are installed separately from the web server requirements:

```sh
server_app/.venv/bin/python -m pip install -r server_app/requirements-notebook.txt
```

Queries use fresh read-only SQLite connections and close them immediately. The
server can be running or stopped; rerun cells to see updated data. The notebook
auto-detects `db.sqlite3`, respects `STEAMBANK_DB`, or accepts an explicit `DB_PATH`.
It is saved with outputs cleared; clear outputs again before sharing a used copy
if you do not want to include the displayed questions and learner history.

## Checks

```sh
server_app/.venv/bin/python server_app/manage.py check
server_app/.venv/bin/python server_app/manage.py test accounts quiz.tests
```

Tests cover answer locking, duplicate requests, ownership, CSRF, private source
paths, question-by-question delivery, quit/resume, history retention, repeat
selection, balancing, duplicate content, and immutable import versions. Account
tests also cover signup/verification, password reset, CSRF, login throttling,
provider state/PKCE, mocked Google/Microsoft/Apple callbacks, explicit provider linking,
ownership across devices, and legacy
history adoption/merging. Account-management checks cover disabled email changes,
password/CSRF protection for deletion, throttling, rollback on failure, removal of
only the requesting account's data, and loss of access on other devices.
Apple checks exercise the cross-site POST callback,
signed client secrets, signed identity validation, relay addresses, and rejection
of wrong audiences, issuers, expired tokens, and invalid signatures. Test signing
keys are generated in memory. No real provider account is contacted in these tests.

Optional browser checks require Python Playwright and a Chromium-compatible
browser. They must run against a separate test database to avoid adding test
attempts to your real history. For example, in one terminal:

```sh
export STEAMBANK_DB=/tmp/steambank-browser-test.sqlite3
server_app/.venv/bin/python server_app/manage.py migrate --noinput
server_app/.venv/bin/python server_app/manage.py import_questions
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend server_app/.venv/bin/python -u server_app/manage.py runserver 127.0.0.1:8001 --noreload > /tmp/steambank-browser-test.log 2>&1
```

In another terminal using a Python environment with Playwright:

```sh
python server_app/quiz/tests/check_browser.py --database /tmp/steambank-browser-test.sqlite3
```

The browser checks create separate verified test accounts in the specified QA
database and sign in through the UI. The browser check completes 100-question and chapter attempts, checks desktop/
phone layouts, inspects API payloads, simulates lost responses and competing answer
requests, saved results, and resuming an exam after reviewing an older test. It
also verifies history directly against the test database.

The progress-specific browser check uses the same isolated test server/database:

```sh
python server_app/quiz/tests/check_progress_browser.py --database /tmp/steambank-browser-test.sqlite3
```

It checks section expansion, desktop/phone tables, question-bank navigation, understanding
updates and recovery across attempts, learner isolation, and exam resume.

The account UI check creates an account through the signup form and reads its
verification/reset links from the QA terminal log. Keep
`STEAMBANK_SOCIAL_LOGIN_ENABLED=false` for this check of the email-only interface:

```sh
python server_app/accounts/check_browser.py --database /tmp/steambank-browser-test.sqlite3 --mail-log /tmp/steambank-browser-test.log
```

It checks signup, email verification, password recovery, sign-out, another browser
recovering the same exam, password changes, the simplified account page, confirmed
account deletion, and narrow phone layouts. It refuses
the normal app database. Stop the QA server when finished; it is separate from
your normal server and history.

## Next stages

This server binds to loopback for local testing. Before public hosting, implement
device-session policies, question request limits,
production settings, and PostgreSQL setup. Email accounts are implemented;
provider integration is retained but switched off for now. Re-enabling it, live
credentials, and email delivery still need operator setup.
Use HTTPS, secure cookies, an explicit host allowlist, and a shared cache for
allauth's rate limits when running multiple server workers. The current local
cache is per process. Section access, free trials, promo codes, and Stripe-hosted
checkout are implemented; connect your Stripe account as described below before
accepting payments. Public deployment is still a separate step.
The parent README retains those product requirements and later learning refinements.

Framework references: [Django 5.2 documentation](https://docs.djangoproject.com/en/5.2/)
and [Django's CSRF guidance](https://docs.djangoproject.com/en/5.2/howto/csrf/).

## Section purchases, trial access, and promo codes

Select a section on its class page and choose **Unlock section** to open its
checkout. Checkout shows the section code and name, question and chapter counts,
a promo-code field, and a **Buy** button showing the remaining total. There is no
separate Upgrade plan page. Each section costs **$30 CAD once**, with no recurring
subscription. A section purchase unlocks
that section's full question bank and exams. All accounts start with **zero**
fully unlocked sections, with free samples available in every section by default.
Migration `0006` resets existing section grants once, including
the earlier automatic grants for existing accounts. It closes unfinished full
sessions while retaining their answers and history. Free trials remain available,
and subsequent promo-code or paid unlocks are retained across restarts.

Each account can study **every section** for free without activating a trial.
Starting normal chapter practice or a sample section exam automatically saves up to
**three questions per chapter** (all available questions if a chapter has
fewer than three). Fourth Class sections have no chapter divisions, so their trial
contains three questions total. Chapter practice and the sample section exam use
that same fixed sample. Restarting, signing in elsewhere, or reimporting questions
cannot rotate the trial into the rest of the bank. The sample has no time expiry.
Upgrading keeps the trial's answers and progress. Full-access restrictions are
enforced by the server, including direct question and answer requests. Migration `0007` allows
one saved trial per account and section, preserving existing trial samples.

Edit **`server_app/promo_codes.csv`** by hand or in a spreadsheet:

```csv
code,expiry,max_uses,discount_percent
free,2026-11-30,-1,100
```

| Column | Meaning |
| --- | --- |
| `code` | Code to share. Letters, numbers, hyphens and underscores; up to 64 characters. Matching ignores case and surrounding spaces. |
| `expiry` | Last valid day, `YYYY-MM-DD`, inclusive through 11:59:59 p.m. in America/Edmonton. |
| `max_uses` | Lifetime successful redemptions across all people and sections. `-1` means unlimited; `0` disables the code. |
| `discount_percent` | Whole-number discount from 1 to 100. `100` unlocks immediately for free; `50` leaves $15 CAD to pay. |

For example, adding `friends50,2026-12-31,10,50` would create a 50%-off code for ten
section purchases. Only the `free` row is included initially. It expires at the end
of **November 30, 2026**, even though its use count is unlimited. Three-column CSVs
without `discount_percent` are also accepted and mean 100% off.

Save the CSV to apply edits to the next code submission; no restart is needed.
The app never rewrites it. Codes are not served to browsers. Missing, duplicate or
malformed entries fail closed with a customer-friendly error. Removing a code or
lowering its limit prevents future use but does not remove access already granted.

Usage counts live in the database, not the CSV. Redeeming again for an already
owned section does not consume another use. Increasing `max_uses` raises the total
allowed; renaming a code creates a new counter. An open discounted Stripe checkout
reserves a use until Stripe confirms payment, cancellation or expiry, preventing
two buyers from taking the last use. Checkout expires after one hour. Its quoted
discount is honoured for that checkout even if the CSV changes or the code's date
passes in the meantime. A partial discount never grants access without payment.

Deleting an account removes its section access and free trials. Minimal payment
records (without user profile or card data) and global promo-use counters remain
for payment reconciliation. Pending payments cannot recreate a deleted account.

## Connect Stripe, Apple Pay, and Google Pay

The code is ready for Stripe **hosted Checkout**. Card details and wallet buttons
are handled on Stripe's page. No publishable key, Apple sign-in configuration, or
Google sign-in configuration is required for this payment flow.

1. Add these values to your existing **`server_app/.env`**, preserving email and
   other settings. Start with Stripe's test-mode keys:

   ```dotenv
   STRIPE_SECRET_KEY=sk_test_your_key_here
   STRIPE_WEBHOOK_SECRET=whsec_your_endpoint_secret_here
   STEAMBANK_PUBLIC_URL=https://your-domain.ca
   ```

2. In Stripe, configure a **snapshot-event webhook** at
   `https://your-domain.ca/payments/stripe/webhook/` for
   `checkout.session.completed`, `checkout.session.async_payment_succeeded`, and
   `checkout.session.expired`. Use that endpoint's signing secret above. Keep the
   trailing slash. Stripe must be able to reach this public HTTPS endpoint.
3. Enable **Apple Pay** and **Google Pay** in Stripe's payment-method settings.
   The hosted checkout offers eligible card wallets automatically; display depends
   on the browser, device, saved wallet and Stripe settings. Apple Pay on hosted
   Checkout needs no separate merchant certificate or website-domain registration.
   See [Stripe Apple Pay](https://docs.stripe.com/apple-pay?platform=web) and
   [Stripe Google Pay](https://docs.stripe.com/google-pay?platform=web).
4. Restart `sh run.sh` to install the Stripe SDK, apply migrations, and load the keys.
   Test a full-price purchase, a partial discount, and a free code before switching
   to matching live-mode keys and webhook configuration.

For a local Stripe test, set `STEAMBANK_PUBLIC_URL=http://127.0.0.1:8000`, run your
server, then forward events with the Stripe CLI:

```sh
stripe listen --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.expired --forward-to http://127.0.0.1:8000/payments/stripe/webhook/
```

Use the signing secret printed by that CLI session. A real test checkout can be
completed using Stripe's test card `4242 4242 4242 4242`, a future expiry, and any
three-digit CVC. Do not use test cards in live mode. Wallet tests need an eligible
device and a configured wallet. See [Stripe fulfillment and testing](https://docs.stripe.com/checkout/fulfillment).

Without both Stripe keys, payment buttons clearly say payments are unavailable;
100%-off codes still work. Prices are calculated on the server. Access is granted
only after a signature-verified Stripe notification or a server-side Stripe lookup
confirms the correct purchase, amount, currency and paid status. A success URL or
client-supplied price cannot grant access. Repeated notifications are idempotent.

If the webhook was unavailable, Stripe retries delivery. To also recheck unfinished
checkouts and recover expired promo holds manually:

```sh
cd server_app
.venv/bin/python manage.py reconcile_payments
```

This rechecks Stripe; it does not submit a payment. Lost checkout-creation responses
are retried using the original order and idempotency key. Django admin provides
read-only purchases, promo usage and trials, plus editable manual section access.

Plan/payment regressions run with:

```sh
.venv/bin/python manage.py test quiz.tests.test_plans quiz.tests.test_payments
```

They use temporary promo files, mocked Stripe transport,
and real webhook-signature verification, so no real payment account is needed.
The browser check is `quiz/tests/check_plans_browser.py`. Use a separate QA database
and a temporary CSV selected with `STEAMBANK_PROMO_CODES_FILE`; give it unexpired
`free` (100%) and `half` (50%) codes. Leave Stripe keys empty for that browser check.
