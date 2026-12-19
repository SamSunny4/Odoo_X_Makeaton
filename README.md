# FirstGear

Local driving school demo for Pune. Use fictional data only. Main includes the public course page (custom stone/orange/peach/charcoal palette with realistic Pune photography), cross-platform PWA install support & mobile bottom tab bar, site-wide dark mode toggle, student registration (with blank Form 2 PDF download), office records, payments, manual callbacks, daily scheduling, breakdown recovery with weighted vehicle equalisation, the admin fleet & instructor compliance panel, and the revenue & fleet economics dashboard. Start with [the checkout instructions](#start-a-checkout).

## Academy walkthrough

Run migrations before opening an existing demo. Use the role home pages to reach the new tools.

- **Students** can find three available starts from Home, then move or cancel from My schedule. Moves within three hours go through the office. Late cancellation requires acknowledgement and spends one credit. The office can configure up to 60 minutes of pickup time on each learner record. A preferred coach is a preference, not a guarantee.
- **Office staff** can book a free trial after marking it requested. For enrolled Car + Licence learners, enter the licence issue date and choose **Reserve familiar test car**. Options prioritise the most-used eligible vehicle. Reservations block school resources for the course duration. They do not contact an external RTO. Record the result on the licence form after the test. A fail or absence creates a follow-up. A pass opens a review and refresher offer.
- **Recovery** restores eligible same-time bookings in chronological order, including a replacement coach when needed. Open issues can be moved individually. The banner checks for changes every 20 seconds while the tab is visible. Tomorrow's reminders are in-app only. The office can follow up by phone for unacknowledged changes.
- **Learning centre** offers practice questions, scores, recommendations, class attendance, a typed enrolment confirmation and document storage. Scores use the mean of each skill's ratings, then average the practical and latest quiz percentages. They do not certify readiness. Learners can create a revocable seven-day family link. Anyone holding it can read the summary. In loopback mode use a different browser on this computer.
- **Demo privacy** — Use fictional files only. Private attachments are restricted to the learner and office. JPEG, PNG and PDF headers are checked with a 2 MB limit. Files and signatures are stored in the local SQLite database without additional encryption or malware scanning. The typed acknowledgement is a demo, not a certified signing service.
- **Performance & payroll** includes period collections, learner conversion, first attempts, fuel, outages, CSV export and teaching pay at the current instructor rate. Demo coaches start at INR 250/hour. Set actual rates through Instructors. Use **Fuel, service & fines** to record purchases, estimate service dates from two or more dated readings and confirm the actual driver after matching a completed lesson. The itemised bill supports separate licence service and government fees. Use the print dialog to save as PDF.
- **Voice leads** accepts reviewed fictional JSON from the voice notebook. Paste one object or up to 50 records with a name, demo phone and course code. Exact retries are skipped. The text chatbot runs separately and never sends enquiries to Django.

## Student registration and sign-in

1. Open [Register](http://127.0.0.1:8000/register/) while signed out. Choose a state and indicate whether you have a learner’s licence. The same Form 2 is available for all listed locations.
2. If you choose **No**, download the blank Form 2 PDF to fill by hand before submitting. Keep the downloaded document private. Registration does not submit a government application.
3. Enter a fictional name, a unique 10-digit phone starting with `000` such as `0000000817`, course, **Gender** (`Female`, `Male`, or `Prefer not to say`), **Preferred lesson time** (`Morning` or `Afternoon` dropdown), and optional pickup area. An optional **Prefer woman instructor** checkbox appears only when **Female** or **Prefer not to say** is selected (and is cleared server-side for other choices). Select **Continue to verification**, then **Show demo code**. Enter the six digits shown and choose **Verify and continue**. Only then does the school receive a pending registration. No charge or booking is created. A callback enquiry alone does not create a login.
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

Select [Forgot password?](http://127.0.0.1:8000/forgot-password/) from sign-in, enter your registered number, request a code and verify it in the same browser. Set a new password within 30 minutes and sign in again. This also works if the initial password setup expired. Only active student accounts linked to a school registration with a matching phone and username are eligible. Staff, seeded username accounts and unlinked records need operator assistance.

### Phone verification modes

Run `.\.venv\Scripts\python.exe manage.py migrate` before starting the updated server. The default `FIRSTGEAR_OTP_MODE=offline` works on loopback with fictional `000` numbers only. It displays the code to anyone using that flow, so it provides no proof of ownership. Keep demo data separate and never expose the offline server through a proxy or tunnel.

Codes allow five attempts within five minutes. Wait 60 seconds between requests, including when testing recovery just after registration. Each number allows five requests per hour and each client IP allows twenty. Failed deliveries count toward these limits. Registration and recovery expire after 30 minutes. Pending details and provider handles stay in Django database sessions. Run `manage.py clearsessions` regularly to remove expired sessions. The next send prunes challenge rows older than one hour.

#### Enable Firebase SMS for an HTTPS environment

1. Register a Firebase web app. Enable Phone authentication, allow India in the SMS region policy and authorize your HTTPS domain. Follow [Firebase web phone authentication](https://firebase.google.com/docs/auth/web/phone-auth). Use standard reCAPTCHA. Review [SMS pricing](https://cloud.google.com/identity-platform/pricing), billing and quotas before sending. Start with Firebase fictional test numbers and configured codes in an isolated test project.
2. Set these environment variables in the server process and restart Django. Replace all example values with your own settings. Django does not read a .env file automatically.

```powershell
$env:FIRSTGEAR_OTP_MODE = "firebase"
$env:FIRSTGEAR_HOST = "school.example.com"
$env:FIREBASE_API_KEY = "web-api-key"
$env:FIREBASE_AUTH_DOMAIN = "project-id.firebaseapp.com"
$env:FIREBASE_PROJECT_ID = "project-id"
$env:FIREBASE_APP_ID = "web-app-id"
$env:FIREBASE_SERVER_KEY = "same-project-server-api-key"
```

3. Serve Django over HTTPS with secure cookies and ensure Django detects HTTPS. Configure trusted proxy handling and client IP forwarding at the deployment boundary if needed. Keep the demo development server private. Restrict the browser key to your site and the server key to Identity Toolkit and your server IP. If the separate server key is omitted, Django uses the web key, which can fail with browser-only restrictions. Never supply service account credentials as web config.
4. Test registration and recovery on the authorized domain. The browser loads Firebase for reCAPTCHA. Django [requests an SMS](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/sendVerificationCode) and [checks the code](https://docs.cloud.google.com/identity-platform/docs/reference/rest/v1/accounts/signInWithPhoneNumber) directly with Google. This can create a Firebase phone account. Django keeps managing passwords and dashboard access. Firebase errors never enable on-screen codes. To return to a local demo, restart the isolated local checkout with `FIRSTGEAR_OTP_MODE=offline`.

Before public deployment, review phone consent, data retention, login throttling, SMS abuse controls and production hosting. The rest of this checkout is still a local demo.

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
- **Booking eligibility** — Use active profiles, a verified instructor licence valid for the lesson date, a matching teaching skill and current vehicle insurance. Cars require dual controls. Entered PUC, fitness and road-tax dates must cover the lesson. Mark a breakdown or leave to flag existing bookings for reassignment.
- **Instructor access** — For a new instructor, open the instructor detail page and choose **Create instructor login**. Seeded instructors already have accounts after running the updated seed command.
- **Recovery** — Confirm a spare before the lesson starts or choose **Rebook at a different time**. The learner can acknowledge the new assignment in My schedule. The office timetable lists unacknowledged changes. No external message is sent.
- **Enquiries** — Public callback requests create due-today tasks. Verification reuses the same browser's latest matching web enquiry when it is still unconverted and has no licence record. Review shared phone numbers on the office record before enrolment.
- **Seeded alerts:** `seed_demo` idempotently populates fictional `VehicleProfile` (`CAR01`–`CAR12`, `SCOOT01`–`SCOOT06`) and `InstructorProfile` (`I01`–`I10`) rows, including `CAR07` (service due soon & PUC expiring soon), `CAR02` (insurance expiring soon), `I03` (licence expiring soon), and `I09` (4 years experience warning).

Run the fleet & instructor tests with `.\.venv\Scripts\python.exe manage.py test timetable.tests.FleetAndInstructorPanelTests`.

### Car usage equalisation score (`Load balance`)

`rank_vehicles_for_equalisation()` in `timetable/fleet.py` ranks eligible vehicles (lower score = assign next) and powers both `/timetable/fleet/equalisation/` and breakdown replacement suggestions (`suggest_vehicles_for_lesson`). Inactive vehicles and vehicles with an active outage are excluded.

- **`Total Score = L + C + F + O + S + B + D`**
  - **`L` (Daily load):** `+1.0` per scheduled teaching minute today (`booked` + `completed`).
  - **`C` (Daily cost):** `0–20`, normalized across eligible vehicles (`cheapest = 0`, `costliest = 20`).
  - **`F` (Fuel efficiency):** `0–15`, inverted `avg_kmpl` (`highest km/L = 0`, `lowest km/L = 15`).
  - **`O` (Odometer wear):** `0–15`, normalized across eligible vehicles (`lowest km = 0`, `highest km = 15`).
  - **`S` (Service headroom):** `+25` if overdue, `+10` if due soon (≤500 km or ≤14 days).
  - **`B` (Breakdowns, 30d):** `+15` per `VehicleOutage` in the last 30 days.
  - **`D` (Expired doc)** is zero for eligible vehicles. Vehicles with expired documents are excluded before ranking.
- **Bar width & colours:** `vehicle_score / highest_eligible_score × 100%`; teal for rank `#1` (**Next**), red for overdue service or expired document, slate for others.
- **Tie-breaker & fallback:** `(score, minutes_today, vehicle.code)`. When no profile metrics are set, ordering falls back cleanly to `(minutes_today, vehicle.code)`.

## PWA, mobile UI, themes & brand assets

### Progressive Web App (PWA)
FirstGear is installable on **Android Chrome, iOS Safari (Add to Home Screen), and desktop Chrome/Edge** without external dependencies:

| Route / Asset | Purpose |
| --- | --- |
| `/manifest.webmanifest` | Web App Manifest (`display: "standalone"`, shortcuts for Register & Sign in, PNG icons `192`, `512`, `512` maskable) |
| `/sw.js` | Root-scoped service worker (`Service-Worker-Allowed: /`). Caches **only** public static assets and `/offline/` — never authenticated HTML, POST forms, or learner data |
| `/offline/` | Clean offline fallback page ([core/templates/core/offline.html](core/templates/core/offline.html)) |
| [static/core/pwa.js](static/core/pwa.js) | Registers `/sw.js`, drives the navbar **Install app** button via `beforeinstallprompt`, and shows a Share → Add to Home Screen hint on iOS Safari |
| [static/brand/](static/brand/) | PNG app icons (`icon-192.png`, `icon-512.png`, `icon-512-maskable.png`, `apple-touch-icon.png`) |

On desktop Chrome/Edge, visit `http://127.0.0.1:8000/` and click **Install app** in the top navbar. Real phones require **HTTPS** (or `localhost`) for service worker activation and installation.

### Mobile UI & Dark Mode
- **Dark / Light toggle:** Top-right **Dark / Light** button on every page ([static/core/theme.js](static/core/theme.js)), persisted in `localStorage` (`fg-theme`) with a pre-paint initializer in [templates/base.html](templates/base.html) to avoid flash on reload. Also syncs `<meta name="theme-color">`.
- **Two coordinated themes:**
  - **Public landing & registration (`body.landing`):** `#DDDCDB` stone, `#FD7B41` orange, `#EDBF9B` peach, and `#3C4044` charcoal (with dark-mode variants in [office/static/office/landing.css](office/static/office/landing.css)).
  - **Internal dashboards:** Royal Cobalt / Midnight Navy / Sky Blue tokens in [static/core/base.css](static/core/base.css) shared by `revenue.css`, `office.css`, `timetable.css`, `fleet.css`, and `week.css`.
- **Mobile layout (`≤ 48rem`):** Fixed bottom tab bar for signed-in roles (Admin: Home, Timetable, Learners, Fleet, Revenue; Instructor: Home, Schedule; Learner: Home, Schedule, Progress, Record), `viewport-fit=cover` safe-area insets, `16px` inputs (prevents iOS Safari auto-zoom), and `44px` minimum tap targets.
- **Landing page sections & photography:** Photorealistic hero (`office/static/office/firstgear-pune-real.jpg`), **Real roads, calm training** 2-card showcase (`firstgear-fleet-banner.jpg`, `firstgear-lesson-scene.jpg`), followed by redesigned **Choose your course** cards with tier badges, metadata chips, and checkmark inclusions. Preview all brand assets at **`http://127.0.0.1:8000/static/brand/preview.html`**.

## Standalone experiments and reviewed voice import

| Folder | Purpose | Run command |
| --- | --- | --- |
| [chatbox/](chatbox/) | Isolated offline FAQ + callback-capture chatbox sandbox on port `8010` (does not touch `db.sqlite3` or site templates yet) | `.\.venv\Scripts\python.exe -m chatbox.server --port 8010` (tests: `python -m unittest chatbox.tests`) |
| [ai_calling/](ai_calling/) | Self-contained Google Colab voice receptionist notebook (`faster-whisper` → Gemini API or local `Qwen2.5-1.5B-Instruct` → `edge-tts` → Gradio UI + JSON lead export) | Upload `ai_calling/firstgear_ai_calling_colab.ipynb` to Google Colab |

## Current status & pending items

- **Implemented & active:** public landing page with realistic Pune photography, showcase strip, redesigned course cards, and custom `#DDDCDB / #FD7B41 / #EDBF9B / #3C4044` theme; Royal Cobalt internal dashboard theme; site-wide Dark / Light mode toggle; cross-platform PWA (`manifest.webmanifest`, privacy-safe `/sw.js`, `/offline/`, PNG icons, `Install app` button); mobile bottom tab bar & touch polish; layout fixes across `core`, `office`, and `timetable` (balanced 3×2 grids, consistent spacing, stylesheets moved to `extra_head`); student registration with blank Form 2 PDF download, `Gender` dropdown, conditional `Prefer woman instructor` checkbox, and phone verification/recovery (`offline` and optional `firebase` modes); office intake/search/trial/single-charge conversion; document checkboxes & learner's licence alerts; exact integer-paise payment ledger & collections by course; manual callbacks; daily timetable with conflict checks & 3-hour cancel rule; Car 7 breakdown recovery powered by weighted car usage equalisation; lesson progress notes; admin fleet & instructor management; and the admin revenue & fleet economics dashboard.
- **Verification** — Run `manage.py test` for the full suite, including callback retries, verified registration, licence attempts, payment dates, booking eligibility, recovery and learner acknowledgement.
- **Local server tip (Windows):** `config/settings.py` runs with `DEBUG = False`, which caches compiled templates in memory. After editing templates or forms, confirm only one `runserver` process is bound to port `8000` (check `Get-NetTCPConnection -LocalPort 8000 -State Listen`), restart it, and hard-refresh (`Ctrl+Shift+R`) for updated static JS/CSS.
- **Pending / deferred:**
  - The chatbot is intentionally isolated. See [sandbox usage](chatbox/README.md).
  - **WhatsApp bot** (`plan/05_WhatsApp.md`) — kept pending; no Meta credentials, business number, or public HTTPS webhook configured. The landing page shows an honest fallback note instead of claiming a live bot.
  - **Out of 20-hour scope:** GST invoicing, statutory Form 14/15 registers, portfolio gallery, and live telephony webhooks (e.g. Twilio/Exotel).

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

Use a fresh demo database and three browser profiles. Verify that the CAR07 booking is still in the future. Reseeding preserves original dates. As office staff, find Demo Trial, enrol in Car Learner, record ₹3,750 and book tomorrow at 07:45 with I01 and CAR02. Confirm the ₹3,750 balance. This learner has no login.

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
| `coach_demo_02` through `coach_demo_10` | Instructors I02 through I10 | `.local/<username>.txt` |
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

Stop the server with Ctrl+C. Verify the checkout and confirm its data can be discarded. Delete only the disposable `db.sqlite3` and its sidecars, the demo password files and `.local/secret-key`. Check for any demo logs and screenshots separately. Repeat for each checkout and review copy after judging as described in the [privacy plan](plan/04_Privacy_and_Security.md). Keep the main `.local/` directory intact because it also holds linked worktrees and the relay. Recreate the demo with `migrate` and `seed_demo`. There is no automatic database cleanup or public database reset route.
