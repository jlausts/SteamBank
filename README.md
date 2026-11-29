# SteamBank

The next stage is in [server_app/](server_app/README.md): a local Django server
with SQLite, one-question-at-a-time delivery, persistent answer history, chapter
understanding progress, email accounts, and exam selection that prioritizes unused
questions. With Python 3.11+ installed, start it with `sh run.sh` and open
http://127.0.0.1:8000/.
The first run creates `server_app/.venv` and downloads the required packages;
later runs reuse them. The virtual environment and local database are ignored by
Git. See the server README for setup details. The original question sources remain intact.

Open [new_tests/index.html](new_tests/index.html) for the current combined
4th-, 3rd-, and 2nd-Class quiz: 7,099 questions across 12 exam sections.
This is the offline development prototype. Edit the source files and rebuild;
direct edits to the generated HTML will be overwritten.

## Project files 

| Location | Purpose |
| --- | --- |
| `questions/` | All 12 original question text files, retained for future additions and corrections. |
| `old_html/` | Required inputs for the current 2nd- and 3rd-Class importer. |
| `templates/exam_app.html` | App layout. |
| `templates/exam_app.css` | App styling. |
| `templates/exam_app.js` | Exam selection, chapter practice, scoring, review, and browser storage. |
| `scripts/build_all_quizzes.py` | Collects all three banks and builds the combined app. |
| `scripts/parse_4th_questions.py` | Parses the 4th-Class text files and validates their starred answer keys. |
| `tests/` | Source-fidelity, build, and browser checks for the current app. |
| `new_tests/` | Rebuildable output: `index.html` and `import_report.json`. |
| `server_app/` | Next-stage local server, database models/migrations, API, interface and tests. See its README for setup and behaviour. |

The obsolete 4th-Class prototype, its template and browser checks, duplicate
standalone class pages, older generated data, and historical notes have been
removed. The active parser and its tests are retained.

## Build and check

Python 3.10 or later is sufficient for the build and unit tests; they use only
the standard library. Run from the project directory:

```sh
python3 scripts/build_all_quizzes.py
python3 -m unittest discover -s tests -v
```

The build recreates `new_tests/` if it is missing. Use `--output-dir PATH` to
put both output files elsewhere. It produces only the combined application.
Generated output and Python caches are excluded by `.gitignore`.

Optional browser checks require Python Playwright and a Chromium-compatible
browser. With Microsoft Edge installed at the following path:

```sh
python3 tests/check_all_quizzes_browser.py --browser /opt/microsoft/msedge/msedge
```

The checks cover question imports, safe HTML embedding, reproducible builds,
300 balanced exam samples, sequential chapter dots, fresh chapter starts,
locked answers, results and review, saved exams, phone layouts, and offline use.

## Current behaviour

- Choose a class, section, and either a chapter or **100 random questions**.
  Fourth Class has no chapter divisions and offers the 100-question mode.
- Each chapter attempt starts fresh, shuffles once, and advances through dots
  in that order. **Next** sits below the answers. Correct and incorrect answers
  both complete a question; answered questions do not repeat automatically.
- Exams draw 100 distinct questions with a roughly even chapter mix, then group
  them in chapter order, shuffling within each chapter. Short chapters contribute
  what they can; otherwise chapter counts differ by at most two questions.
- The first answer is final. Blue, green, and red dots mean unanswered, correct,
  and wrong. Any dot opens its question for answering or locked review.
- Remaining questions and percentage correct appear above a progress bar.
  During a session, accuracy is correct answers divided by questions answered.
- Completed exams and chapters show the score and missed questions. **Show
  correct answers** is unchecked by default. Exam chapter results are expanded.
  **Practice exam again** and **Practice chapter again** start fresh attempts.
- Exam order, answers, and position are saved under `steambank_exam_v2_all`.
  **Quit exam** appears beside Next during an unfinished 100-question exam and
  beside **Resume exam**. After confirmation, it discards that saved attempt
  and returns to the same section's exam setup. Cancelling keeps the attempt.
  Practice records and the auto-next preference use `steambank_practice_v2`;
  starting a chapter clears only its prior records. Browser storage is local to
  that browser and file origin. If unavailable, the current session still works.

## Question sources

| Class | Sections | Questions | Active import source |
| --- | --- | --- | --- |
| 4th | 4A, 4B | 1,527 | `questions/4th/*.txt` |
| 3rd | 3A1, 3A2, 3B1, 3B2 | 2,420 | `old_html/3rd Class ABSA Quizlet.html` |
| 2nd | 2A1, 2A2, 2A3, 2B1, 2B2, 2B3 | 3,152 | `old_html/2nd Class ABSA Quizlet.html`, plus text for diagram/prompt recovery |

The original text files for **all three classes** are kept in `questions/`.
Fourth-Class text changes are read on rebuild. The current importer still uses
legacy HTML for the 2nd- and 3rd-Class question arrays, answer keys, and chapter
names; general edits to those classes' text files are not yet imported. Keep
`old_html/` until those importers have been migrated and checked against the texts.

The import preserves supplied answer keys, including F/G choices, rather than
making technical corrections. It repairs five malformed choice formats, keeps
lettered lists within prompts, and restores 19 missing prompts from matching
2nd-Class text entries. Questions retain content-based IDs.

Twenty-one questions refer to unavailable diagrams: 19 in 2nd Class and two in
4th Class. They are excluded from random exams; the 2nd-Class questions remain
labelled in chapter practice. Diagram questions omitted by the original HTML
are not silently added. The 4th-Class parser also records omitted headings,
formatting decisions, duplicate questions, and source warnings.

See [new_tests/import_report.json](new_tests/import_report.json) for source
checksums, counts, formatting repairs, and warnings from the latest build.

## Server development and future requirements

The offline generated HTML still embeds the entire catalog. The new
[server_app/](server_app/README.md) uses the same `collect_catalog()` importer to
populate a versioned database. Selection and grading now run on the server,
questions are delivered individually, answer history is retained, and balanced
exams prefer unused content before the least-used/oldest repeats. Ordinary text
selection/copy is blocked on question content. These features are implemented in
the server stage; the notes below retain the larger product plan.

### Requirements to implement later

Recorded November 26, 2026. These are not features of the offline prototype.
Server delivery, answer logging, and baseline understanding progress are now
implemented locally, along with verified email accounts and password recovery.
Google/Microsoft/Apple sign-in integration is saved for later and switched off
by default; the current app offers email/password only. Provider activation and
real email delivery are configured in [server_app/.env.example](server_app/.env.example); see the
[account setup guide](server_app/README.md#sign-in-and-create-an-account).
Payments and sharing controls remain future work. The stack is Python
with Django and local SQLite, with PostgreSQL and Render proposed for hosting.
The target is up to 1,000 users; expected
simultaneous usage still needs to be established before sizing the hosting.

**Accounts and sign-in**

- Offer **Sign in with Google**, **Microsoft**, and **Apple** later (integration
  retained in the server but hidden and disabled; enabling the feature and adding
  provider credentials restores the options).
- Also offer email/password account creation and sign-in, including for people
  without Gmail or who do not want to use Google sign-in. A Google account must
  not be required to use the service.
- Include email verification and password recovery (implemented in the server;
  verification/reset emails print to the terminal until SMTP is configured).
- Keep one signup email per account, with no option to add or change addresses.
  Account settings offer change password, sign out, and delete account. Deletion
  requires the current password and removes the account's saved progress.

**Payments and access**

- Stripe hosted Checkout supports cards, **Google Pay** and **Apple Pay** on eligible devices.
- Associate paid access with the user's account and check access on the server
  before delivering questions.
- Each section is a **$30 CAD one-time purchase**. All accounts start with zero
  fully unlocked sections, with automatic free access to three questions per chapter in every section.
- Buy a section directly from its class page; checkout shows the remaining total
  on the buy button after applying a promo code.
- Edit `server_app/promo_codes.csv` to issue free or percentage-discount codes.
  Free codes unlock immediately; partial discounts still require confirmed payment.
- Stripe keys and a webhook must be configured before accepting payments; see the
  [server setup instructions](server_app/README.md#connect-stripe-apple-pay-and-google-pay).
  Google sign-in and Google Pay are separate features.

**Detecting and limiting account sharing**

- Give the site owner an admin view of an account's sessions across different
  computers/devices, including browser/device labels, login times, last activity,
  and overlapping active sessions.
- Flag signs of multiple people using one paid account, particularly concurrent
  activity from different devices. The goal is to discourage a group of people
  sharing one purchase.
- Plan for configurable simultaneous-session limits and the ability to end
  sessions. Decide the limits and warning/enforcement behaviour before launch.
- Session data can indicate sharing; it cannot establish who is using a device.
  Allow for legitimate device changes, and do not treat an IP change or multiple
  registered devices alone as proof of account sharing.

**Delivering and protecting questions**

- Deliver one question at a time from the server. Keep the full question bank,
  exam selection, answer keys, and grading on the server; do not embed them in
  downloadable HTML or JavaScript. Return feedback after the answer is submitted.
- Disable ordinary text selection and copy actions for displayed question text
  and answer choices to discourage casually copying the bank into another
  database. Keep account forms, keyboard answering, and accessibility usable.
- This copying restriction is a deterrent, not a guarantee: content displayed
  in a browser can still be recovered through developer tools, network responses,
  screenshots, or OCR. Do not promise that displayed questions cannot be copied.
- Back the interface restrictions with authenticated access, server checks that
  a question belongs to the user's attempt, request limits, and monitoring for
  automated bulk collection. Exact thresholds remain an implementation decision.

**Answer history and chapter understanding**

- Log every accepted answer on the server so the user can see their learning
  progress by chapter and identify what to practise next. Keep the answer history,
  rather than overwriting it with only the latest score.
- Each answer record should identify the user, question and its version,
  section/chapter, exam or practice attempt, selected answer, server-graded
  correctness, and submission time.
- Record one answer per question occurrence in an attempt. Reopening a coloured
  dot, reviewing feedback, or retrying the same network request must not create
  another learning attempt or increase a correct-answer streak.
- Keep learning history separate from the current exam/chapter attempt. Starting
  a fresh chapter still resets its attempt score and dots, but must not erase the
  user's cumulative answer history or chapter understanding. The current local
  prototype's resettable progress object is not this future learning record.

Implemented understanding rule, evaluated separately for each learner and current
question version. **Your progress** in the server app's header shows expandable
section/chapter totals and red/green bars, using all accepted answer history:

| Answer history for that question | Understanding status |
| --- | --- |
| Never answered | Not tried |
| Correct on the first-ever answer | Understood |
| Incorrect on the first-ever answer | Needs practice; correct streak starts at zero |
| One subsequent correct answer after that initial error | Needs practice; correct streak is one |
| Two consecutive correct answers after that initial error | Understood |
| Another wrong answer before reaching two consecutive correct answers | Needs practice; reset the correct streak to zero |
| A wrong answer after previously being understood | Needs practice again; reset the streak and require two consecutive correct answers |

“Consecutive” means consecutive graded answers to **that question**, across
attempts, not answers to two different questions. Preserve the first-ever outcome
when a new exam or chapter attempt starts.

The server's **Your progress** page also keeps a dated test history for every exam
and chapter practice, including stopped and unfinished tests. Completed tests have
**View results** so earlier scores can be compared with later ones. Starting a new
test never overwrites those records; explicit account deletion removes them.

- Chapter understanding percentage = understood questions / total questions in
  the chapter × 100. **30 understood out of 50 means 60% understood.**
- Display understood, needs-practice, and not-tried counts separately. Example:
  **50 total · 30 understood (60%) · 12 need practice · 8 not tried**.
- Keep exam percentage correct separate from understanding progress. The latter
  is a practice-based indicator, not a validated probability of knowing the
  subject or passing the real exam. Untested questions are not failed questions.
- Historical reports should retain the question version used for grading, so
  later edits to prompts or answer keys do not silently rewrite old attempts.

Suggested refinements to decide before implementing the rule:

- Require the two recovery successes in separate practice sessions, preferably
  separated in time. An immediate repeat after viewing the correct answer is
  weak evidence of lasting learning. The exact qualifying interval is undecided.
- Treat a first correct answer as provisional evidence and schedule a later
  check; a correct multiple-choice answer can be a guess. The requested baseline
  still counts it as understood unless the product rule is changed explicitly.
- The later-error reset policy above was confirmed and implemented with the
  understanding progress page. Requiring a minimum time between recovery answers
  remains undecided; the current rule counts distinct accepted answer occurrences.
- Consider later review of understood questions, and eventually different
  questions testing the same concept, to distinguish remembering an answer from
  understanding the topic. Review scheduling and any expiry of understood status
  remain undecided.

Relevant approaches and research for that later implementation:

- **Mastery tracking:** the proposed rule uses an explicit practice criterion to
  classify a question. Two correct answers is a product heuristic, not a universal
  educational standard or a validated threshold for this question bank.
- **Spaced retrieval practice:** research supports returning to material across
  spaced learning sessions for retention. This supports considering delayed
  checks, but does not establish the exact two-answer rule for these multiple-choice
  questions. See [Rawson and Dunlosky (2011), Optimizing schedules of retrieval
  practice](https://pubmed.ncbi.nlm.nih.gov/21707204/).
- **Bayesian knowledge tracing:** a more advanced approach estimates knowledge
  from answer history while accounting for guesses and mistakes. It requires
  skill/concept modelling and suitable data; consider it later if the simple
  rule proves insufficient. See [Baker, Corbett and Aleven (2008), Improving
  Contextual Models of Guessing and Slipping](https://www.cs.cmu.edu/~rsbaker/EDMGuessSlip2008P.pdf).
