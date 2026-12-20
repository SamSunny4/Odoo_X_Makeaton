# FirstGear Architecture

[Setup and demo](README.md) · [School operations](docs/operations.md) · [Revenue calculations](docs/revenue.md) · [Interface](docs/interface.md)

FirstGear runs as a local Django 5.2 application with SQLite. Django renders pages and authorizes requests. JavaScript adds charts, schedule alerts and theme controls. The installed app can display an offline fallback. Reading school records and saving changes require the Django server.

---

## 1. High-Level System Overview

```mermaid
flowchart TB
    Browser["Browser / Installed PWA (Desktop & Mobile)"]
    SW["Service Worker (/sw.js) — static cache & /offline/"]
    URLs["config/urls.py"]

    subgraph Apps["Django Apps"]
        Academy["academy/ (self-booking, study, documents, family access and reports)"]
        Core["core/ (courses, roles, home, revenue, PWA endpoints)"]
        Office["office/ (landing, registration/OTP, intake, ledger, licence, callbacks)"]
        Timetable["timetable/ (scheduling, conflicts, breakdowns, fleet, instructors, equalisation)"]
    end

    DB[("SQLite (db.sqlite3)")]
    Static["static/ (base.css, theme.js, pwa.js, brand assets)"]

    subgraph Standalone["Standalone tools"]
        Chatbox["chatbox/ (port 8010 offline FAQ + callback sandbox)"]
        Voice["ai_calling/ (Google Colab voice receptionist notebook)"]
    end

    Browser <--> SW
    Browser --> URLs
    URLs --> Academy
    Academy --> DB
    Voice -. reviewed JSON import .-> Academy
    URLs --> Core
    URLs --> Office
    URLs --> Timetable
    URLs --> Static
    Core --> DB
    Office --> DB
    Timetable --> DB
```

---

## 2. Request & Layering Flow

A typical form submission follows this path.

```
URL (urls.py) → View (views.py: auth/role/CSRF) → Form/Validator (forms.py, validators.py)
              → Service (services.py / fleet.py: business rules & atomic writes)
              → Model (models.py: DB constraints) → Template (.html)
```

| Layer | Responsibility | Key Files |
| --- | --- | --- |
| **Routing & config** | Global URLs, settings, `DEBUG = False`, per-checkout session/CSRF cookie names | `config/urls.py`, `config/settings.py`, `config/wsgi.py` |
| **Auth & roles** | Single-group RBAC (`admin`, `instructor`, `learner`) via `@require_role(...)` | `core/roles.py` |
| **Domain data** | Shared courses, money formatting, `Learner`, `Instructor`, `Vehicle` | `core/courses.py`, `core/models.py`, `core/templatetags/core_money.py` |
| **Office & ledger** | Registration, OTP (`offline` / `firebase`), intake, atomic enrolment, exact integer-paise charges/payments (`confirmed` / `demo` / `reversed`), audited voids/reversals, `Installment` milestones with FIFO allocation & overdue alerts, optional inclusive GST breakup helper, admin **Fees & credits** settings (`/office/settings/` with `CourseSetting` & `SchoolFeeSetting` overrides and per-learner credit control), licence date clamping, callbacks, landing-page chatbox (`/chat/`) & AI voice calling (`/call/`) with shared Gemini/Python hybrid router (`office/ai_brain.py`) | `office/models.py`, `office/pricing.py`, `office/services.py`, `office/forms.py`, `office/validators.py`, `office/otp.py`, `office/views.py`, `office/ai_brain.py` |
| **Timetable & fleet** | Daily/week schedule, optional move proposals, conflict & pickup-buffer checks, optimistic-lock `version` checks, `InstructorBlock` emergency unavailability, overdue outcome review queue, `ContactAttempt` call tracking, 3-hour cancel rule, breakdown recovery, RTO test checklists & post-test odometer/issue reporting (with demo mode preview), vehicle and instructor onboarding checks, weighted equalisation, fleet economics | `timetable/models.py`, `timetable/services.py`, `timetable/recovery.py`, `timetable/leave_views.py`, `timetable/fleet.py`, `timetable/views.py`, `timetable/fleet_views.py` |
| **Academy** | Learner bookings and account recovery, quizzes, family links, private files, printable Digital Lesson Card & advisory test readiness gate, tests, schedule updates, call import and reporting | `academy/booking.py`, `academy/learning.py`, `academy/lesson_card.py`, `academy/mock.py`, `academy/alerts.py`, `academy/intake.py`, `academy/operations.py` |
| **Learner portraits** | Bounded uploads, private portrait access, replacement and course closure | `core/uploads.py`, `academy/portraits.py`, `academy/learning.py`, `office/views.py`, `timetable/services.py` |
| **Revenue** | Office-only totals, period comparison, chart intervals and CSV export | `core/views.py`, `office/services.py`, `office/revenue.py`, `core/templates/core/revenue.html`, `core/static/core/revenue.js` |
| **UI & theming** | Shared layout, dark/light toggle, settings gear popover (**Fees & credits** for admins, **Change password**), grouped admin sub-tabs (**Fleet**, **Instructors**, **Revenue**), instructor **Leave** tab, responsive mobile tab bar, shared public and dashboard themes | `templates/base.html`, `templates/account_actions.html`, `static/core/base.css`, `static/core/theme.js`, `office/static/office/landing.css` |
| **PWA shell** | Web manifest, PNG icons (incl. maskable & iOS touch icon), root-scoped static-only service worker, offline fallback | `core/views.py` (`manifest`, `service_worker`, `offline`), `static/core/pwa.js`, `core/templates/core/offline.html`, `static/brand/` |

---

## 3. Core Data Model

```mermaid
erDiagram
    Learner ||--o| SchoolRegistration : "has"
    Learner ||--o| LicenceRecord : "has"
    Learner ||--o{ TestAttempt : attempts
    Learner ||--o{ Attendance : attends
    Learner ||--o{ Quiz : takes
    Learner ||--o{ SkillMilestone : "tracks skills"
    Learner ||--o| Review : writes
    Learner ||--o| FamilyAccess : shares
    Learner ||--o{ EnrolmentFile : supplies
    Vehicle ||--o{ Fuel : consumes
    Vehicle ||--o{ Fine : incurs
    Lesson |o--o{ Fine : attributed
    Learner ||--o{ Charge : "billed"
    Learner ||--o{ Payment : "pays"
    Learner ||--o{ Installment : "milestones"
    Learner ||--o{ Callback : "follow-up"
    Learner ||--o{ Lesson : "books"

    Instructor ||--o| InstructorProfile : "compliance & onboarding"
    Instructor ||--o{ InstructorLeave : "takes"
    Instructor ||--o{ LeaveRequest : "applies"
    Instructor ||--o{ InstructorBlock : "unavailable"
    Instructor ||--o{ Lesson : "teaches"
    Lesson ||--o{ ContactAttempt : "call log"

    Vehicle ||--o| VehicleProfile : "compliance"
    Vehicle ||--o{ VehicleOutage : "outages"
    Vehicle ||--o{ ServiceLog : "maintenance"
    Vehicle ||--o{ Lesson : "assigned"
    Lesson ||--o| TrainingDraft : "private observations"
    Lesson ||--o{ WeatherOverride : "reviewed forecast"
    Vehicle ||--o{ VehicleIssue : "office review"
    Lesson |o--o{ VehicleIssue : "reported during"
    Lesson ||--o| TestChecklist : "post-test check"
    VehicleOutage |o--o{ TestChecklist : "triggered"
```

### Booking and ledger rules

- SQLite uses `IMMEDIATE` transactions. Booking checks and writes run together so competing reservations see the latest committed schedule.
- A paid lesson uses a credit. Free trials and test-car reservations occupy time without spending paid lesson credits. Slot checks cover shifts, leave, pickup time, learner availability, vehicle eligibility, outages and conflicting reservations. Lessons are booked individually; a recurring batch / course auto-scheduler is not yet implemented. See [school operations](docs/operations.md) for cancellation and recovery rules.
- Charge, payment, and installment amounts use integer paise. Unique request keys protect against duplicate submissions (including `Fuel` and `Fine`). Each learner can have one initial charge. Extra charges and additional credits are recorded together (and reopen `completed` courses). `Payment.status` keeps `demo` checkouts and `reversed` entries out of balances, collections, revenue, and FIFO installment allocation; voided charges are similarly excluded.
- `enrol_learner()` creates default `Installment` milestones once (50/50 split with a lesson-number trigger for Car/Two-Wheeler courses; 100% due on enrolment for Refresher). `gst_breakdown()` computes an optional, informational inclusive GST split (`5%`, `12%`, or `18%`) separating taxable school services from exempt `gov` fees using exact integer paise rounding without altering stored ledger totals.
- Admin **Fees & credits** settings (`/office/settings/`, `POST /office/settings/credits/`) store `CourseSetting` and `SchoolFeeSetting` overrides in SQLite (with DB check constraints for positive credits/fees, minimum 15-minute duration, and `free_cancel_hours <= 48`). Live overrides apply via `office/pricing.py` to new enrolments, add-on charges, credit totals, lesson cards, landing page cards, and Gemini’s cached `live_school_snapshot()` while existing billed charges remain unchanged. Admins can also add/deduct (`+/-`) or set exact available credits per enrolled learner with atomic bounds checks.
- `SkillMilestone` rows track per-course `CURRICULUM` progress (`core/courses.py`). `complete_lesson()` and `resolve_lesson_outcome(outcome="taught")` promote matching milestones monotonically. `/academy/lesson-card/<pk>/` renders the printable card and objective `RTO test readiness` summary; `/academy/slots/<pk>/?purpose=test` displays it as an advisory banner.
- Office booking/outcome mutations validate `version` tokens under `select_for_update()` inside `transaction.atomic()`. Optional office moves populate `Lesson.proposed_*` fields so the original confirmed booking and official RTO `test_date` remain intact until acceptance.
- Completed lessons snapshot `instructor_rate_paise` at completion for stable historical payroll. `AccountAccess` and `InstructorProfile` record onboarding error details and confirmed invitation delivery timestamps.
- Licence reminders use calendar months and clamp the day to the final valid day of the target month.

### Weather and instructor workflow

- [Weather service](timetable/weather.py) requests only fixed Pune coordinates, local timezone, forecast duration and hourly forecast fields from Open-Meteo. It sends no booking data. Django caches the hourly series and annotates role-scoped bookings for each local hour intersecting the lesson. The schedule poll checks today and tomorrow.
- A hold is computed separately from the booking status. The [override endpoint](timetable/views.py) checks staff permissions, the submitted lesson version and current alert text under a database transaction. Live notes and checklist writes recheck the decision server-side. See [weather holds](docs/operations.md#weather-holds) for thresholds, caching and offline behaviour.
- Training drafts stay separate from shared progress until completion. Vehicle issues also stay separate from outages. Reports retain the vehicle and reporting instructor when the office moves a booking.
- [Mobile table enhancement](static/core/mobile.js) uses existing column labels and preserves the original forms, controls and links. Without JavaScript, wide tables remain scrollable.

### Revenue data flow

The office opens `/revenue/`. The view selects the date range, then the ledger service aggregates receipts, billing and costs. The trend helper fills dates with no activity and groups long histories into at most 90 intervals. The chart, accessible table and CSV use the same intervals. The browser computes cumulative values locally from the daily or grouped rows.

Outstanding balances use the ledger through today regardless of the chart range. Operating costs are estimates. See [the reconciliation example](docs/revenue.md#reconcile-the-dashboard) for the assumptions and test figures.

---

## 4. Weighted Vehicle Equalisation (`timetable/fleet.py`)

`rank_vehicles_for_equalisation()` scores eligible vehicles after availability and document checks (**lower score = assign next**):

$$\text{Total} = L + C + F + O + S + B$$

| Term | Metric | Range / Penalty |
| --- | --- | --- |
| `L` | Scheduled teaching minutes today (`booked` + `completed`) | `+1.0` per minute |
| `C` | Daily operating cost (`daily_cost_paise`, normalized) | `0–20` |
| `F` | Fuel efficiency (`avg_kmpl`, inverted & normalized) | `0–15` |
| `O` | Odometer wear (`odometer_km`, normalized) | `0–15` |
| `S` | Service headroom | `+25` overdue, `+10` due soon |
| `B` | Breakdowns in last 30 days | `+15` per outage |

---

## 5. Access and privacy

- The mock test at `/academy/mock-test/` is public. The full [licence guide](http://127.0.0.1:8000/academy/licence-guide/) requires an enrolled learner account. The learning centre stores separate quiz results.
- Protected views check the account role. Learner-specific routes check ownership. Office staff manage the ledger, imports and school reports. Either the learner or office staff can create, replace, or revoke a family link before its seven-day expiry (blocked after withdrawal). Treat the URL as private.
- The document endpoint accepts JPEG and PNG files up to 2,000,000 bytes and allows PDF for non-photo proofs. The server checks the file signature and stores content in SQLite. Only the office and the associated learner can download it. Signature checks do not scan for malware. Use fictional files only.
- `POST /register/` requires one `photo` file. `POST /academy/files/<pk>/` accepts a replacement as `proof` with `kind=photo` from the learner or office. Both routes use the same image processing and unique learner/file-kind constraint.
- `GET /academy/portrait/<pk>/` serves only the photo. Instructors need a linked lesson in `booked` or `needs_reschedule` status. The general file download route remains restricted to the owner and office.
- `POST /office/learners/<learner_id>/close/` requires an admin, a reason of `completed` or `withdrawn` and `confirm=yes`. [The migration](core/migrations/0003_learner_course_exit.py) backfills existing completions. [Portrait tests](academy/test_portraits.py) cover access, replacement and deletion.
- [Portrait processing](academy/portraits.py) uses Pillow for validation, orientation, cropping and metadata removal. A random session key references the processed JPEG in Django’s local memory cache until phone verification, for up to 30 minutes. A multi-worker deployment would need a shared private cache. Registration writes the `EnrolmentFile` photo row only after successful verification. The separate portrait endpoint checks ownership, office role or an active assigned booking and returns private, non-cacheable responses.
- [Course closure](docs/operations.md#course-completion-and-withdrawal) removes the photo in the same transaction as the completion or withdrawal. Only the generic placeholder is public. Original generated fixtures in `core/demo_portraits` are separate from uploads. Database deletion cannot revoke files previously saved elsewhere or old backups.
- Registration uses local demo codes by default. See [registration](docs/registration.md) for limits and Firebase configuration. Demo checkout records ledger entries without taking payment credentials or moving money.
- The service worker caches static assets and the offline page. Authenticated HTML and form submissions stay out of its cache.

---

## 6. Interface and standalone tools

The shared layout lives in `templates/base.html`. Theme tokens in `static/core/base.css` support light and dark mode. The [interface reference](docs/interface.md) describes mobile navigation and PWA assets.

| Tool | Boundary |
| --- | --- |
| [Chatbox](chatbox/README.md) | Connected on the landing page via `POST /chat/` (per-day fingerprint dedup, `web_enquiry` session linking, Gemini hybrid routing on nuanced/unmatched queries with Python fallback, live hands-free voice call bar via `chatbox/static/voice_call.js`, welcome-only quick-reply chips). Also runs standalone offline on port 8010 saving leads locally. |
| [Voice receptionist](ai_calling/README.md) | Connected on the landing page via `POST /call/` (reads `GEMINI_API_KEY`, `GEMINI_MODEL`, and `FIRSTGEAR_SCHOOL_PHONE` from `.env` or environment; opens the hands-free **FirstGear AI Call** UI with pause detection, filler grace, structured JSON lead extraction, and **Save callback request**, or falls back to a `tel:` dialer link when no key is set). Standalone Colab notebook and manual `/academy/calls/` import remain available. |

See [verification commands](README.md#verify-changes) for checks and tests.
