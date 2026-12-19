# Shared contract | Read before coding

The [20-hour plan](../Implementation_Plan.md) owns the clock. This file fixes names so three sessions can work independently. Only the developer approves contract changes. If blocked, report the missing field or function and continue local tests with fixtures. Never patch another session's files.

## 1. Ownership and baseline

For hours 0–2 only, A prepares a runnable common starting point. After the developer commits it, ownership is exclusive.

| Owner | May change | May read |
|---|---|---|
| A | `config/`, `core/`, root `templates/` and `static/`, `integration_tests/`, `manage.py`, dependencies, ignore rules and run instructions | Both apps via the interfaces below |
| B | `timetable/**` only, including its URLs, templates, migrations, tests and seed function | Core models, course constants, role helpers |
| C | `office/**` only, including its URLs, templates, migrations, tests and seed function | Core models, course constants, role helpers |
| Developer | Main checkout, planning documents, contract decisions and merges | All branches |

B and C never import each other. Both depend only on `core` and Django. A may call each app's public functions at request time or from the seed command. Core models never import feature models. No new packages after the split without developer approval. Run `makemigrations timetable` or `makemigrations office` only for your app.

## 2. Shared data frozen at hour 2

Use Django User and Groups. Exactly one role per interactive account. Use integer internal primary keys, aware timestamps, Asia/Kolkata for business times and integer paise for all amounts. The following Python names and stored codes are shared.

| In `core` | Fields or functions |
|---|---|
| `core.roles.role_of(user)` | Returns `admin`, `instructor`, `learner` or `None` for anonymous, missing or conflicting roles. No implicit privilege escalation. |
| `core.roles.require_role(*roles)` | View decorator. Require login, deny unlisted roles. Every view also scopes the selected records. |
| `core.models.Learner` | `user` nullable OneToOne to User, `name`, `phone` as text, `source`, `stage`, `course_code`, `has_ll` boolean, `preferred_time`, `pickup`, `instructor_preference`, `added_credits` integer default 0, `created_at`. Optional text defaults to empty. |
| `core.models.Instructor` | `user` nullable OneToOne, unique `code`, `name`, `shift_start` and `shift_end` as local TimeFields. One continuous shift per instructor for this demo. |
| `core.models.Vehicle` | Unique `code` and `kind` in `car` or `scooter`. B owns outages and availability in its app. |
| `core.courses.COURSES` | Dict keyed by course code. Each value is a dict with `label`, `kind`, `minutes`, `included`, `price_paise`, `inclusions` as display text. |

| Code | Kind | Minutes | Included on enrolment | Price in paise |
|---|---|---:|---:|---:|
| `two` | scooter | 30 | 10 | 350000 |
| `car` | car | 45 | 20 | 750000 |
| `plus` | car | 45 | 20 | 1050000 |
| `refresh` | car | 60 | 1 | 70000 |

Demo decisions. One current course per learner. Refresher defaults to car. A trial request creates no scheduled lesson. Stages are `enquiry`, `trial` and `enrolled`. Sources are `web`, `call`, `walk_in` and `whatsapp`. A seeds the roster. After seeding, only C changes learner fields. B reads enrolled learners and derives reservations and consumption from lesson states. Course and stage cannot change after enrolment.

## 3. Page and function boundaries

A sets up the following baseline URLs and placeholders before branching. Replace placeholders only inside your own app. Keep template names under `app/templates/app/`. Extend `base.html`, blocks `title` and `content`. A provides `role` in context, flash messages and shared classes `.panel`, `.grid`, `.btn`, `.table-wrap`, `.badge`, `.warning` and `.error`. Use semantic forms with labels. Extra CSS stays app-scoped.

| Owner | URL names and required arguments | Purpose |
|---|---|---|
| A | `login`, `logout` (POST), `home` at `/home/` | Login, role-specific landing, sign-out |
| B | `timetable:day` at `/timetable/`, `timetable:history` with `learner_id` | Admin board, own schedule for others, authorised skill history |
| C | `office:landing` at `/`, `office:index` at `/office/`, `office:detail` with `learner_id`, `office:collections` | Public courses and intake, staff search, learner record and owner totals |

A includes `timetable.urls` under `/timetable/` and `office.urls` under `/`. Public intake is the only anonymous business action. Each app adds local actions inside its own namespace. A's login redirects to `home`. Learner detail is admin or self. History is admin, self or an instructor with a current assignment. Instructors never see office records.

Each feature app supplies `services.py` with these stable functions. Baseline implementations return empty data. Real functions return only values authorised for the caller. Templates never receive an unrestricted query.

- B · `timetable.services.summary(user)` returns a dict with `next_lesson` (display string or empty), `available`, `reserved`, `used` (integers for learner, otherwise None) and `unresolved` (count scoped to role).
- C · `office.services.summary(user)` returns `balance_paise` (integer for linked learner, otherwise None) and `expiry_alerts` (integer count for admin, otherwise None). A supplies a `rupees` template filter in `core_money`.
- Both · `seed.py` exports `seed(today)` with a local date argument. A's `seed_demo` creates core rows, then calls office, then timetable. Use stable keys and skip existing scenarios. Rerunning never duplicates charges, lessons or credits. No destructive reset in the seed command.

## 4. Test data and consistency

- A creates demo usernames `office_demo`, `coach_demo` and `learner_demo`. Link the coach to `I01`, the learner to `Demo Learner`. Use a second unlinked enrolled learner `Demo Peer` for negative tests. Both take `car`. Add other fictional learners for the no-spare case. Supply passwords locally, never in Git or chat.
- A seeds `I01`–`I10` with morning and evening shifts, `CAR01`–`CAR12`, `SCOOT01`–`SCOOT06`. I01 and I02 work 06:00–13:00. C seeds a half-paid course for Demo Learner. B seeds eleven completed lessons, one past booking awaiting completion, and a future CAR07 booking. The pending note is a booked slot whose end has passed. Keep dates relative to local today.
- For the no-spare test, B temporarily marks all spare cars unavailable in an isolated fixture. Do not alter the main Car 7 demonstration. Use controlled times for automated tests.
- A booking reserves one credit, a completed or late-cancelled lesson uses one. A flagged school disruption holds the original reservation for recovery. Moving it transfers that reservation. Releasing it for school reasons restores the credit. No penalties for school incidents.
- `available = included + added_credits − reserved − used` for enrolled learners. `unused = available + reserved`. Example after lesson 12 with one future booking, 8 unused = 7 available + 1 reserved. Never present those as 7 lessons remaining.
- C adds one credit and one charge atomically for an approved extra or another refresher. B never changes money. If no credit is free, explain how staff can add one. No cross-app signals.

## 5. Security and handoff

Follow [privacy and security](04_Privacy_and_Security.md). Keep input fictional. No uploads, government identifiers, payment credentials, third-party calls or debug dumps. POST with CSRF for writes, scope objects on every request, and never trust a submitted role, amount due, credit count or learner ownership.

At each checkpoint, commit only your files and report **commit hash, changed paths, tests run, visible result, next dependency**. If a test did not run, say so. Wait for the developer's merge signal before updating from main.
