# FirstGear

FirstGear is a local driving school management app for Pune. Office staff, instructors and learners share a timetable, progress records and payment history. It runs on Django 5.2 and SQLite with server-rendered pages and local JavaScript.

**Use fictional data only.** Keep the development server on loopback. The default verification code appears on screen, payments are simulated and test-car reservations stay inside the school.

[Start](#start-a-checkout) · [Demo](#two-minute-demo) · [Revenue](docs/revenue.md) · [Architecture](ARCHITECTURE.md)

## Project guide

| Task | Reference |
| --- | --- |
| Register a learner, recover access or configure optional Firebase verification | [Registration and phone verification](docs/registration.md) |
| Identify a learner, update a photo or record withdrawal | [Instructor photo guide](docs/operations.md#identify-a-learner) · [Course closure](docs/operations.md#course-completion-and-withdrawal) |
| Schedule a trial, handle a breakdown, use the Lesson Card, manage installments, fees/credits or fleet | [School operations](docs/operations.md) |
| Compare billing and payments, reconcile balances, check installments/GST breakup and export a CSV | [Revenue panel](docs/revenue.md) |
| Find the routes, models, access rules and calculation code | [Architecture](ARCHITECTURE.md) |
| Review the mobile layout, themes, static assets and offline fallback | [Interface reference](docs/interface.md) |

## Start a checkout

Use PowerShell from the checkout root with Python 3.13 and uv installed. Install from the committed pins in each new checkout. The school records work offline. The optional [weather check](docs/operations.md#weather-holds) uses the internet for Pune forecasts. To avoid forecast requests, set `$env:FIRSTGEAR_WEATHER = "off"` before starting Django.

```powershell
uv venv --python 3.13
uv pip sync requirements.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open [the course list](http://127.0.0.1:8000/) or [sign in](http://127.0.0.1:8000/login/). The Django server must stay running for booking and other data changes.

Each checkout generates its own secret key, SQLite database and random demo passwords. Open the corresponding local text file privately to sign in. Django’s development server runs a recovery check every minute. For a deployed server run one separate `python manage.py recover_schedule --watch` process. See [automatic recovery](docs/operations.md#automatic-recovery) for deadlines and credit rules.

Use separate browser profiles to see all roles at once. Keep these files out of Git, screenshots and chat.

| Account | Access | Password file |
| --- | --- | --- |
| `office_demo` | School office | `.local/office_demo.txt` |
| `coach_demo` | Instructor I01 | `.local/coach_demo.txt` |
| `coach_demo_02` through `coach_demo_10` | Instructors I02 through I10 | `.local/<username>.txt` |
| `learner_demo` | Demo Learner | `.local/learner_demo.txt` |

For new accounts see [Instructor and walk-in account access](docs/operations.md#instructor-and-walk-in-account-access). The office issues a private invitation. The recipient verifies their phone and chooses a password.

### Update an existing checkout for learner photos

Stop the local server first. From the checkout root, install Pillow with the other pinned dependencies, apply the course status migration and fill missing demo portraits.

```powershell
uv pip sync requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_portraits
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

The migration marks existing passed or fully used training-only courses as complete and removes any stored passport photos for those courses. The seed command matches both the fictional name and phone number. It skips closed courses and existing uploads. It does not create learners or change bookings. A fresh `seed_demo` already includes this step.

Use a [fictional sample](core/demo_portraits/) to try [registration](docs/registration.md#passport-photos). The number of photos added depends on which sample learners are present in your checkout.

Run `seed_demo` again after updating a feature app. It calls `office.seed.seed(today)` followed by `timetable.seed.seed(today)` and preserves existing passwords. For a lost password, run `.\.venv\Scripts\python.exe manage.py changepassword learner_demo` with the relevant account name. A manual change leaves the original text file stale.

## Two-minute demo

Use separate browser profiles for the three roles. Check the CAR07 booking before presenting. Reseeding preserves the original dates. If the booking has passed, create another future lesson with Demo Learner, CAR07 and I01 during the morning shift.

1. **Instructor** — Open **My schedule → Report vehicle issue → Full breakdown** on the future CAR07 lesson. Confirm the outage to test reassignment. **Send issue to office** alone leaves bookings unchanged.
2. **Office** — Open the timetable and review the affected lesson. Review the automatic offer in **Schedule recovery**. Try an overlapping booking for a different learner with the replacement vehicle to demonstrate conflict protection.
3. **Learner** — Check the updated vehicle, accept the offer and confirm credits stayed the same. Open the [mock test](http://127.0.0.1:8000/academy/mock-test/) and the enrolled study guide.
4. **Office** — Open [Revenue](http://127.0.0.1:8000/revenue/), compare the daily and running views, inspect outstanding balances and export the selected period.

## Instructor workflow

Use **Home** to find the next pickup, **My schedule** for training notes and weather alerts, and **Tasks** to review lesson drafts and RTO checklists. See [school operations](docs/operations.md#training-notes-and-vehicle-issues) and the [mobile interface](docs/interface.md#phone-layouts).

## Optional tools

- **AI Call & Chatbot (website + `.env`):** Copy [.env.example](.env.example) to `.env` (gitignored) and set `GEMINI_API_KEY`, optional `GEMINI_MODEL` (default `gemini-2.5-flash-lite`), and `FIRSTGEAR_SCHOOL_PHONE`. With a key set, the landing-page **Call** buttons open the hands-free **FirstGear AI Call** UI (`POST /call/`, live pause detection, structured lead extraction, callback saving) and the [chatbot](chatbox/README.md) (`POST /chat/`, also with live voice call mode) routes nuanced/unmatched questions to Gemini with automatic fallback to Python. Without a key, **Call** buttons open the device's default phone dialer (`tel:`) for `FIRSTGEAR_SCHOOL_PHONE`, and the chatbot runs Python-only.
- The standalone [chatbot sandbox](chatbox/README.md) also runs offline on port 8010 for isolated testing.
- The [voice receptionist notebook](ai_calling/README.md) runs in Google Colab; office staff can review exported JSON and paste up to 50 fictional calls into **Home → Import voice leads**. Exact retries are skipped. No live telecom or WhatsApp integration is configured.

## Verify changes

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test core
.\.venv\Scripts\python.exe manage.py test
```

Django uses cached templates with debugging disabled. Restart the local server and refresh the page if templates or assets appear stale. Run migrations after pulling schema changes.

## Project history

The [original brief](ProblemSatement.md), [initial scope](Enhanced_Problem_Statement.md), [implementation plan](Implementation_Plan.md), [hackathon audit](plan/06_Hackathon_Audit.md), [workflow audit & resolution status](docs/workflow-audit.md) and [historical worktree notes](docs/worktrees.md) describe earlier reviews and fixes. Use the project guide above for current behaviour.

## Remove a disposable demo

Stop the server with Ctrl+C. Verify the checkout and confirm its data can be discarded. Delete only the disposable `db.sqlite3` and its sidecars, the demo password files and `.local/secret-key`. Check for any demo logs and screenshots separately. Repeat for each checkout and review copy after judging as described in the [privacy plan](plan/04_Privacy_and_Security.md). Keep the main `.local/` directory intact because it also holds linked worktrees and the relay. Recreate the demo with `migrate` and `seed_demo`. There is no automatic database cleanup or public database reset route.
