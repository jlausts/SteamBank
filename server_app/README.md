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

For local testing, opening the app creates an anonymous learner associated with
an HttpOnly browser session cookie. A new browser/private window or cleared cookies
creates a different learner. History persists in SQLite, but there is no recovery
or cross-device identity until accounts are implemented. The learner model has an
optional Django user relationship for that later integration.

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
The **Your progress** button on session setup opens understanding progress for the
selected class, calculated from this saved history.

## Understanding progress

Each exam section starts as a collapsed button showing its overall red/green bar,
understood count, total questions, and percentage. Select it to reveal the chapter
table; select it again to hide it. Multiple sections can be expanded. Returning
to setup preserves the chosen section, chapter, and session type.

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
| `Learner` | Browser learner; optional future account link. |
| `Bank`, `Section`, `Chapter` | Catalog structure and ordering. |
| `Question` | Versioned prompt, choices, key, eligibility and content fingerprint. |
| `Attempt` | Owner, mode, section/chapter, status, cursor, dates and start key. |
| `AttemptItem` | Exact question version, exam position and first display time. |
| `Answer` | One accepted graded answer per attempt item, with timestamp. |
| `QuestionHistory` | Per-learner content allocation/display counts and dates. |

| Endpoint | Result |
| --- | --- |
| `GET /api/bootstrap/` | Catalog metadata and most recent resumable exam/results. |
| `GET /api/progress/<class_id>/` | Current learner's section/chapter understanding counts and percentages; no question content. |
| `POST /api/attempts/` | Create an exam or chapter attempt; metadata only. |
| `GET /api/attempts/<id>/` | Saved cursor, counts and dot/chapter status. |
| `POST /api/attempts/<id>/question/` | One question at the supplied `position`; records first display/cursor. |
| `POST /api/attempts/<id>/answers/<position>/` | Accept one `answer` letter and return that question's feedback. |
| `POST /api/attempts/<id>/quit/` | Close the attempt while retaining history. |
| `GET /api/attempts/<id>/results/` | Completed scores and review metadata; no question text or keys. |

All API requests require the current learner session. All mutations require a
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

Then visit `/admin/`. No administrator account or default password is supplied.
The admin is separate from learner sign-in, which is still future work.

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
server_app/.venv/bin/python server_app/manage.py test quiz.tests
```

Tests cover answer locking, duplicate requests, ownership, CSRF, private source
paths, question-by-question delivery, quit/resume, history retention, repeat
selection, balancing, duplicate content, and immutable import versions.

Optional browser checks require Python Playwright and a Chromium-compatible
browser. They must run against a separate test database to avoid adding test
attempts to your real history. For example, in one terminal:

```sh
export STEAMBANK_DB=/tmp/steambank-browser-test.sqlite3
server_app/.venv/bin/python server_app/manage.py migrate --noinput
server_app/.venv/bin/python server_app/manage.py import_questions
server_app/.venv/bin/python server_app/manage.py runserver 127.0.0.1:8001 --noreload
```

In another terminal using a Python environment with Playwright:

```sh
python server_app/quiz/tests/check_browser.py --database /tmp/steambank-browser-test.sqlite3
```

The browser check completes 100-question and chapter attempts, checks desktop/
phone layouts, inspects API payloads, simulates lost responses and competing answer
requests, and verifies history directly against the test database.

The progress-specific browser check uses the same isolated test server/database:

```sh
python server_app/quiz/tests/check_progress_browser.py --database /tmp/steambank-browser-test.sqlite3
```

It checks section expansion, desktop/phone tables, setup preservation, understanding
updates and recovery across attempts, learner isolation, and exam resume.

## Next stages

This server binds to loopback for local testing. Before public hosting, implement
the already recorded Google/email accounts, payments/access checks, account linking,
device-session policies, request limits, production settings, and PostgreSQL setup.
Google Pay, Apple Pay, and public deployment are not implemented in this stage.
The parent README retains those product requirements and later learning refinements.

Framework references: [Django 5.2 documentation](https://docs.djangoproject.com/en/5.2/)
and [Django's CSRF guidance](https://docs.djangoproject.com/en/5.2/howto/csrf/).
