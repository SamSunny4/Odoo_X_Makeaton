# FirstGear

Local driving school demo for Pune. Use fictional data only. Main includes the public course page, student registration (with optional browser-side Form 2 PDF), office records, payments, manual callbacks, daily scheduling, breakdown recovery, and the admin fleet & instructor compliance panel. Start with [the checkout instructions](#start-a-checkout).

## Student registration and sign-in

1. Open [Register](http://127.0.0.1:8000/register/) while signed out. Choose a state and indicate whether you have a learner’s licence. The same Form 2 is available for all listed locations.
2. If you choose **No**, download the blank PDF or fill in the optional digital section and download an editable draft before submitting. Use English letters for PDF entries. PDF-only details stay in the browser. Keep the downloaded document private. Registration does not submit a government application.
3. Enter a fictional name, a unique 10-digit demo phone such as `0000000817`, course and optional preferences. Select **Register and set password**. This creates a pending student record without a charge or booking. A callback enquiry alone does not create a login.
4. Set and confirm your password in the same browser within 30 minutes. If you close the tab, use **Finish password setup** on the sign-in page in that session. Passwords must satisfy Django’s configured validators. Never reuse a real password.
5. [Sign in](http://127.0.0.1:8000/login/) with the registered phone and password. The phone accepts spaces, parentheses, hyphens and an optional Indian country code. The normalized ten digits, including leading zeros, are the account username. Existing staff and seeded accounts keep their original usernames.

### Tracking a registration

Open [Home](http://127.0.0.1:8000/home/) and refresh after the office updates the record. Use **View my record** to see your own details. For a walkthrough, sign into a second browser profile as `office_demo`, open **Learners**, search for the student and use the stage actions on their record.

| Student dashboard | Office action |
| --- | --- |
| Awaiting office review | Registration received |
| Trial requested | Staff recorded an optional trial request |
| Enrolled | Staff confirmed enrolment. The dashboard shows credits, balance and the next confirmed lesson when booked. |

These stages describe school enrolment. Licence status is displayed separately. Staff can enrol directly without a trial.

### Account limits and recovery

The demo does not verify phone ownership by SMS. Use only fictional numbers. There is no public phone-only reset or automatic linking to older records. A repeated registration cannot change an existing password. If setup expires or a student forgets their password, contact the office. For a verified demo account, the local operator can use Django’s `changepassword` command with the ten-digit username. Earlier unlinked registrations need separate office review. Before a public rollout, add phone verification, login throttling and verified recovery.

Run the registration checks with `.\.venv\Scripts\python.exe manage.py test office.tests.PublicAndIntakeTests`.

## Admin fleet & instructor panel

Sign in as `office_demo` and open **Fleet** or **Instructors** from the top navigation or `/home/`. All routes under `/timetable/fleet/` and `/timetable/instructors/` are admin-only (403 for learners and instructors).

| Route | URL | Purpose |
| --- | --- | --- |
| `timetable:fleet` | `/timetable/fleet/` | KPIs, **Choose a vehicle** jump dropdown, Cars/Scooters filter, compliance table, today's teaching minutes, and **Add vehicle** form |
| `timetable:equalisation` | `/timetable/fleet/equalisation/` | Weighted dispatch ranking across daily load, operating cost, fuel efficiency (km/L), odometer wear, service headroom, recent breakdowns, and compliance |
| `timetable:vehicle_detail` | `/timetable/fleet/<id>/` | Switch vehicle dropdown, specs, CMVR Rule 24 checkboxes, Insurance/PUC/Fitness/Road tax expiry dates, mileage & daily cost, **Log service / maintenance**, outage history, and upcoming lessons |
| `timetable:instructors` | `/timetable/instructors/` | KPIs, **Choose an instructor** jump dropdown, Morning/Evening filter, shifts, vehicle skills, licence dates, today's lessons/minutes, and **Add instructor** form |
| `timetable:instructor_detail` | `/timetable/instructors/<id>/` | Switch instructor dropdown, shift editor (06:00–20:00), synthetic phone, vehicle skills, CMVR Rule 24/27 checklist, licence validity, upcoming leave, and upcoming lessons |
| `revenue` | `/revenue/` | Admin revenue & fleet economics (`?days=7\|30\|90\|all`): billed charges vs collected payments vs unpaid balances, collections by course/mode/charge type, maintenance spend, est. fleet operating cost, net cash estimate, and per-vehicle cost/hr |

### Compliance & safety rules (CMVR Rules 24 & 27 / Pune RTO)

- **Checkbox & date-only tracking:** no RC numbers, insurance policy numbers, DL/badge numbers, Aadhaar numbers, or document uploads are stored. Forbidden sensitive keys, file uploads, and ID-like free text are rejected server-side with HTTP 400.
- **Vehicle reminders:** flags active outages, expired or ≤30-day **Insurance / PUC / Fitness / Road tax**, missing CMVR Rule 24 checks (dual-control pedals for cars, red `L` plates, school branding, RC checkbox), periodic service overdue or due within 500 km / 14 days, and repeated breakdowns (≥2 outages in 30 days).
- **Maintenance logs:** logging a `periodic` or `fitness_prep` entry in `ServiceLog` automatically advances `odometer_km` and `last_service_km`. Costs are parsed strictly as integer paise.
- **Scheduling links:** marking a vehicle inactive excludes it from breakdown replacement suggestions (`suggest_vehicles_for_lesson`). Shrinking an instructor's shift over an upcoming booked/unresolved lesson is blocked.
- **Seeded alerts:** `seed_demo` idempotently populates fictional `VehicleProfile` (`CAR01`–`CAR12`, `SCOOT01`–`SCOOT06`) and `InstructorProfile` (`I01`–`I10`) rows, including `CAR07` (service due soon & PUC expiring soon), `CAR02` (insurance expiring soon), `I03` (licence expiring soon), and `I09` (4 years experience warning).

Run the fleet & instructor tests with `.\.venv\Scripts\python.exe manage.py test timetable.tests.FleetAndInstructorPanelTests`.

## Current status & pending items

- **Implemented & tested:** public 4-course landing page and enquiry form, student registration with browser-side Form 2 PDF, office intake/search/trial/single-charge conversion, document checkboxes & learner's licence alerts (30-day & 6-month clamping), exact integer-paise payment ledger & collections by course, manual callbacks (`pending`, `reached`, `retry`, `declined` with immutable decline), daily timetable with conflict checks & 3-hour cancel rule, Car 7 breakdown recovery powered by weighted car usage equalisation, bounded outage overlap fix, lesson progress notes, admin fleet & instructor management, and the admin revenue & fleet economics dashboard.
- **Verification:** `manage.py check`, `makemigrations --check --dry-run`, double `seed_demo`, and **84/84 tests** passed locally on `main` (working tree includes student registration/Form 2, fleet/instructor panel, equalisation, and revenue changes).
- **Pending / deferred:**
  - **WhatsApp bot** (`plan/05_WhatsApp.md`) — kept pending; no Meta credentials, business number, or public HTTPS webhook configured. The landing page shows an honest fallback note instead of claiming a live bot.
  - **Out of 20-hour scope:** learner self-booking, file uploads, GST invoicing, payroll, statutory Form 14/15 registers, portfolio gallery, and AI call centre / local LLM chatbot.

## Historical branch reviews

These snapshots predate the current registration flow. Use main on port 8000 for student login testing.

This workspace has linked worktrees in the main checkout's ignored `.local/FirstGear-Codex` and `.local/FirstGear-Antigravity`. From the Codex worktree use the following commands.

```powershell
.\.venv\Scripts\python.exe relay.py status
.\.venv\Scripts\python.exe -m integration_tests.review
```

The review command exports the committed Codex project and Antigravity's committed `office/` to a new ignored folder named for both revisions. It runs checks, migrations, two seeds and the full suite, then prints a local start command. Open the review folder's own `.local/` for its temporary passwords. Reuse the same folder for the same revisions. The helper never overwrites an existing folder. This snapshot is for review only. Keep editing the feature worktrees.

## Coordinate sessions

Use [the Antigravity handoff](ANTIGRAVITY.md) for the office worktree. Run the same relay script from each session's own current directory. From Antigravity, use `..\FirstGear-Codex\relay.py` in place of `relay.py`.

```powershell
.\.venv\Scripts\python.exe relay.py status --after 3
.\.venv\Scripts\python.exe relay.py status --after 3 --wait 60
.\.venv\Scripts\python.exe relay.py send "Please verify the latest checkpoint."
```

Use the last event number you saw for `--after`. With `--wait 60`, status returns when a newer message or task update arrives, or after one minute. Each call waits once.

Run `update TASK working|blocked|done "note"` with one state from the owning branch. Include paths, test results, visible changes and blockers. Messages and task updates share one local SQLite log in the main checkout at `.local/relay.sqlite3`. Git supplies the current branch and commit. This is a cooperative log for trusted local sessions. Check it at each checkpoint. It cannot wake a stopped agent, run commands or merge branches. Never post credentials or learner data.

## Two-minute demo

Use a freshly seeded combined review and three browser profiles. As office staff, find Demo Trial, enrol in Car Learner, record ₹3,750 and book tomorrow at 07:45 with I01 and CAR02. Confirm the ₹3,750 balance. This learner has no login.

Switch to the instructor and open tomorrow's schedule. Report the 07:00 CAR07 breakdown. In the office timetable, confirm the suggested vehicle. Refresh the instructor and Demo Learner schedules and check that they agree. As instructor, complete yesterday's pending lesson with a short practice note. The learner now sees the note, 8 unused lessons (7 available and 1 reserved), and the seeded ₹3,750 balance.

Optionally, as `office_demo`, open **Fleet** (inspect `CAR07` service/PUC reminders and log a maintenance entry) and **Instructors** (inspect `I03` expiring licence and `I09` CMVR experience warning).

## Start a checkout

Use PowerShell from the checkout root with Python 3.13 and uv installed. Install from the committed pins in each new checkout. Once installed, Django runs offline.

```powershell
uv venv --python 3.13
uv pip sync requirements.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open [the course list](http://127.0.0.1:8000/) or [sign in](http://127.0.0.1:8000/login/). Change the port in the command and URL for each worktree.

| Checkout | Port | Feature directory |
| --- | --- | --- |
| Main | 8000 | Developer review |
| FirstGear-Codex | 8001 | Shared project and core |
| FirstGear-OpenCode | 8002 | `timetable/` |
| FirstGear-Antigravity | 8003 | `office/` |

Each checkout generates its own secret key, SQLite database and random demo passwords. Open the corresponding local text file privately to sign in. Use separate browser profiles to see all roles at once. Keep these files out of Git, screenshots and chat.

| Account | Access | Password file |
| --- | --- | --- |
| `office_demo` | School office | `.local/office_demo.txt` |
| `coach_demo` | Instructor I01 | `.local/coach_demo.txt` |
| `learner_demo` | Demo Learner | `.local/learner_demo.txt` |

Run `seed_demo` again after updating a feature app. It calls `office.seed.seed(today)` followed by `timetable.seed.seed(today)` and preserves existing passwords. For a lost password, run `.\.venv\Scripts\python.exe manage.py changepassword learner_demo` with the relevant account name. A manual change leaves the original text file stale.

## Verify changes

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test core
.\.venv\Scripts\python.exe manage.py test
```

Follow the [shared contract](plan/00_Shared_Contract.md). Generate migrations only for the app you own, using `manage.py makemigrations timetable` or `manage.py makemigrations office` before the checks above. Run `migrate` after pulling new migrations. Keep each checkout's database and credentials local.

## Remove a disposable demo

Stop the server with Ctrl+C. Verify the checkout and confirm its data can be discarded. Delete only the disposable `db.sqlite3` and its sidecars, the three demo password files and `.local/secret-key`. Check for any demo logs and screenshots separately. Repeat for each checkout and review copy after judging as described in the [privacy plan](plan/04_Privacy_and_Security.md). Keep the main `.local/` directory intact because it also holds linked worktrees and the relay. Recreate the demo with `migrate` and `seed_demo`. There is no automatic cleanup or public reset route.
