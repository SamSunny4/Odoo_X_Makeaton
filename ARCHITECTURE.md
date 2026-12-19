# FirstGear Architecture

FirstGear is a **Django 5.2 + SQLite** driving school operations platform for Pune, built to run locally and offline-first with server-rendered HTML, vanilla JavaScript, and CSS custom properties.

---

## 1. High-Level System Overview

```mermaid
flowchart TB
    Browser["Browser / Installed PWA (Desktop & Mobile)"]
    SW["Service Worker (/sw.js) — static cache & /offline/"]
    URLs["config/urls.py"]

    subgraph Apps["Django Apps"]
        Core["core/ (courses, roles, home, revenue, PWA endpoints)"]
        Office["office/ (landing, registration/OTP, intake, ledger, licence, callbacks)"]
        Timetable["timetable/ (scheduling, conflicts, breakdowns, fleet, instructors, equalisation)"]
    end

    DB[("SQLite (db.sqlite3)")]
    Static["static/ (base.css, theme.js, pwa.js, brand assets)"]

    subgraph Standalone["Isolated Experimental Modules (not wired into main site)"]
        Chatbox["chatbox/ (port 8010 offline FAQ + callback sandbox)"]
        Voice["ai_calling/ (Google Colab voice receptionist notebook)"]
    end

    Browser <--> SW
    Browser --> URLs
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

Every feature follows the same predictable Django flow:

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
| **Office & ledger** | Registration, OTP (`offline` / `firebase`), intake, atomic enrolment, exact integer-paise payments, demo student checkout, licence date clamping, callbacks | `office/models.py`, `office/services.py`, `office/forms.py`, `office/validators.py`, `office/otp.py`, `office/views.py` |
| **Timetable & fleet** | Daily/week schedule, conflict checks, 3-hour cancel rule, breakdown recovery, CMVR Rule 24/27 compliance, weighted equalisation, fleet economics | `timetable/models.py`, `timetable/services.py`, `timetable/fleet.py`, `timetable/views.py`, `timetable/fleet_views.py` |
| **UI & theming** | Shared layout, dark/light toggle, responsive mobile tab bar, custom landing theme | `templates/base.html`, `static/core/base.css`, `static/core/theme.js`, `office/static/office/landing.css` |
| **PWA shell** | Web manifest, PNG icons (incl. maskable & iOS touch icon), root-scoped static-only service worker, offline fallback | `core/views.py` (`manifest`, `service_worker`, `offline`), `static/core/pwa.js`, `core/templates/core/offline.html`, `static/brand/` |

---

## 3. Core Data Model

```mermaid
erDiagram
    Learner ||--o| SchoolRegistration : "has"
    Learner ||--o| LicenceRecord : "has"
    Learner ||--o{ Charge : "billed"
    Learner ||--o{ Payment : "pays"
    Learner ||--o{ Callback : "follow-up"
    Learner ||--o{ Lesson : "books"

    Instructor ||--o| InstructorProfile : "compliance"
    Instructor ||--o{ InstructorLeave : "takes"
    Instructor ||--o{ Lesson : "teaches"

    Vehicle ||--o| VehicleProfile : "compliance"
    Vehicle ||--o{ VehicleOutage : "outages"
    Vehicle ||--o{ ServiceLog : "maintenance"
    Vehicle ||--o{ Lesson : "assigned"
```

### Key Integrity Rules
- **Exact integer paise:** Every monetary value (`Charge.amount_paise`, `Payment.amount_paise`, `ServiceLog.cost_paise`, `VehicleProfile.daily_cost_paise`) is stored as a positive integer — never floats. Formatted with the `|rupees` filter.
- **Idempotency & atomicity:**
  - `Charge` enforces a `UniqueConstraint` of one `initial` charge per learner and unique `request_key`.
  - `Payment` enforces unique `request_key`, runs inside `transaction.atomic()`, and rejects overpayment past `outstanding_paise`.
  - `add_extra_charge()` atomically creates the charge and increments `Learner.added_credits`.
- **Scheduling invariants:**
  - `Lesson` enforces `end > start` and `rating` in `1..5`.
  - `_validate_slot()` checks enrolled status, vehicle kind match (`car` vs `scooter`), school hours (`06:00–20:00`), instructor shift, leave, vehicle outages, and overlaps (`start < new_end AND end > new_start`).
- **Date clamping:** `add_calendar_months()` clamps days 29/30/31 to the target month's last day for 6-month learner's licence expiry reminders.

---

## 4. Weighted Vehicle Equalisation (`timetable/fleet.py`)

`rank_vehicles_for_equalisation()` excludes inactive or out-of-service vehicles and scores eligible ones (**lower score = assign next**):

$$\text{Total} = L + C + F + O + S + B + D$$

| Term | Metric | Range / Penalty |
| --- | --- | --- |
| `L` | Scheduled teaching minutes today (`booked` + `completed`) | `+1.0` per minute |
| `C` | Daily operating cost (`daily_cost_paise`, normalized) | `0–20` |
| `F` | Fuel efficiency (`avg_kmpl`, inverted & normalized) | `0–15` |
| `O` | Odometer wear (`odometer_km`, normalized) | `0–15` |
| `S` | Service headroom | `+25` overdue, `+10` due soon |
| `B` | Breakdowns in last 30 days | `+15` per outage |
| `D` | Expired Insurance / PUC / Fitness / Road tax | `+20` if any expired |

---

## 5. Security & Privacy Model

- **Role isolation:** `@require_role("admin" | "instructor" | "learner")` on views. Inactive users or users with zero/multiple role groups receive `403`. Learners can only view/pay their own `Learner` record (`filter(user=request.user)`).
- **POST-only sensitive operations:** Learner search submits via POST so contact details stay out of URLs. Sign-out requires POST + CSRF.
- **No ID scans or credentials:** Checkboxes and dates only. `office/validators.py` and `timetable/validators.py` reject file uploads and ID-like patterns (Aadhaar, PAN, DL, card numbers).
- **Demo payment honesty:** `office:learner_pay` (`POST /office/learners/<id>/pay/`) collects no card/UPI/PIN fields, reuses `record_payment()`, and notes that Razorpay integration will be implemented later.
- **Phone OTP modes:** Default `FIRSTGEAR_OTP_MODE=offline` uses loopback `000` numbers with rate limits (5 attempts, 60s cooldown, 5/hr per phone, 20/hr per IP). Optional `firebase` mode requires HTTPS + env vars.
- **Privacy-safe PWA:** `/sw.js` caches only `/static/*` and `/offline/`. Authenticated HTML pages and POST forms are never cached.

---

## 6. Frontend Architecture (Themes, PWA & Mobile)

- **Shared CSS tokens:** `static/core/base.css` defines light (`:root`) and dark (`:root[data-theme="dark"]`) custom properties consumed by `revenue.css`, `office.css`, `timetable.css`, `fleet.css`, and `week.css` (Royal Cobalt / Sky Blue dashboard theme).
- **Landing override:** `office/static/office/landing.css` scopes `#DDDCDB` stone, `#FD7B41` orange, `#EDBF9B` peach, and `#3C4044` charcoal to `body.landing` (used by `/` and `/register/`) with full dark-mode support.
- **Dark mode controller:** Pre-paint inline script in `templates/base.html` reads `localStorage.getItem("fg-theme")` (or OS preference) to prevent white flash; `static/core/theme.js` handles toggles and syncs `<meta name="theme-color">`.
- **Mobile (`≤ 48rem`):** Fixed bottom tab bar (`mobile-tabbar`) for signed-in roles, `viewport-fit=cover` safe-area insets, `16px` inputs (prevents iOS Safari auto-zoom), and `44px` minimum tap targets.

---

## 7. Standalone Modules (Deferred from Main Site)

| Directory | Description |
| --- | --- |
| `chatbox/` | Offline FAQ + guided callback-capture widget on port `8010` (`server.py`, `assistant.py`, `static/`, `tests.py`). Reads `core/courses.py` directly; writes test leads only to `chatbox/sandbox_leads.json`. |
| `ai_calling/` | Self-contained Google Colab notebook (`firstgear_ai_calling_colab.ipynb`) using `faster-whisper` STT → optional Gemini API or `Qwen2.5-1.5B-Instruct` → `edge-tts` (`en-IN-NeerjaNeural`) → Gradio call UI + JSON/CSV lead export. |

---

## 8. Key Operational Notes

- `config/settings.py` runs with `DEBUG = False`, which caches compiled templates in memory. After editing `.html` or `.py` files, restart `runserver` (confirm only **one** process is bound to port `8000` via `netstat -ano | findstr :8000`) and hard-refresh (`Ctrl+Shift+R`) for static assets.
- Seed data is idempotent via `manage.py seed_demo` (calls `office.seed.seed(today)` and `timetable.seed.seed(today)`).
- Verification commands: `manage.py check`, `manage.py test core`, `manage.py test`, and `python -m unittest chatbox.tests`.
