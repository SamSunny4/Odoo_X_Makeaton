# School operations

[Setup](../README.md#start-a-checkout) · [Registration](registration.md) · [Revenue](revenue.md) · [Architecture](../ARCHITECTURE.md)

## From enquiry to first lesson

1. Submit **Request a callback** on the public page. The office sees a task due today. For a walk-in, use **Learners** to enter a lead and record its source.
2. Search by name or phone. Check the warning for shared numbers. A matching verified registration can reuse the latest unconverted web enquiry from the same browser.
3. Choose **Mark trial requested** and **Book free trial**, or enrol directly. A trial reserves a coach and vehicle without consuming paid credit. Use **Create student login** for an unlinked walk-in.
4. Record the first payment in the learner record. The itemised bill separates school and government fees. The browser print dialog can save a PDF.
5. Record pickup time before booking. Choose up to 60 minutes for travel. Increasing it after scheduling requires releasing upcoming bookings first.

## Learner and instructor workflows

### Follow a learner’s progress

1. **Home** shows the next lesson, available credits and balance for enrolled students. The completion ring counts completed practice lessons against included and extra credits. A late cancellation uses a credit without adding a completed lesson.
2. **Learn → Road signs** opens [18 illustrated signs](http://127.0.0.1:8000/academy/road-signs/) in three groups. Select a sign to see the driving action. The drawings follow the [Delhi Traffic Police chart](https://traffic.delhipolice.gov.in/sites/default/files/uploads/2021/LITERATURE/NEW-ROAD-SIGNS.pdf).
3. **Learn → Signs quiz** saves a six-question score and gives feedback for each sign. The public Maharashtra mock test is separate. Only enrolled learners can open the full licence guide.
4. **Progress** shows rated skills, completed lessons, instructor notes and the last five signs quizzes from oldest to newest. The change compares the first and last displayed percentages. An empty score means no rating or quiz has been recorded.
5. **Learn** also links to attendance, enrolment documents and parent access.

### Scheduling and training

- **Learner** — Choose **Book a lesson** on Home. The next three feasible starts use shift availability, course duration, pickup time, vehicle eligibility, teaching skills and previous assignments. Use **My schedule → Upcoming → Manage lesson** to choose another time or review a cancellation. **Calendar** opens the weekly timetable and day picker. A move keeps the same reserved credit. Cancel at least three hours before the lesson to make the credit available again. Inside three hours, contact the office to move a lesson or acknowledge the one-credit cost to cancel. Returning a credit applies only to the same learner’s lesson balance.
- **Instructor** — Check tomorrow’s reminders and the day view. Open the assigned learner’s progress history. After a practical lesson, save one skill, a rating from 1 to 5 and a practice note. Report a breakdown against an upcoming or active booking. On RTO test slots (`purpose="test"`), open **Test notes & vehicle check-in** to complete the safety/maneuver checklist, record test notes, update the vehicle odometer, and report any post-test vehicle issue.
- **Office** — Mark leave or report a vehicle outage. On the timetable, resolve one affected lesson or restore feasible bookings together. Batch recovery keeps start times and tries replacement coaches when needed. If a lesson cannot be placed, suggest another time or release the reservation without charging. Learners can acknowledge changes. The office sees unacknowledged changes and can contact learners manually.

## Licence and teaching

- **Public mock test** — Six questions adapted from the [Maharashtra question bank](https://transport.maharashtra.gov.in/Site/Upload/Pdf/Question-Bank-English.pdf) are scored without sign-in. The full guide adds explanations and six revision exercises after confirmed enrolment. Public attempts do not affect the learner record.
- **Learning centre** — The separate road signs quiz saves scores. Readiness averages each skill’s ratings on a percentage scale, then gives equal weight to the practical average and latest quiz. The report suggests two weaker skills. It is a study aid. Staff can record attendance for theory, road signs and simulator sessions.
- **Family progress** — The learner can create or revoke a seven-day link. Anyone holding it can read scores and recommendations. In loopback mode, use another browser on the same computer.
- **Documents** — Use only fictional samples. The office and the learner may access files. Learners can type an enrolment acknowledgement. The local database stores the files and signature without additional encryption or malware scanning.
- **RTO test** — Enter the licence issue date. For Car + Licence, choose **Reserve familiar test car** within the eligible period. The school reservation uses the course duration. Record the result when the slot ends. A failure or absence creates a callback. A pass opens a review and refresher offer.

### Instructor test checklist & post-test vehicle check-in

Instructors have a dedicated **Test notes & vehicle check-in** screen at `/timetable/lessons/<lesson_id>/test-check/` (`timetable:test_check`), linked from the instructor schedule (`/timetable/`).

- **Timing gates (normal mode):**
  - **Before the test** (`now < start`): checklist is locked until the test begins.
  - **During the test** (`start ≤ now < end`): unlocks **1. During test · Checklist & notes** (6 vehicle & safety checkboxes, 4 driving test maneuver checkboxes, and short `notes`). Saving notes does not require an odometer reading.
  - **After the test** (`now ≥ end`): unlocks **2. After test · Vehicle odometer & issues**. Submitting advances `VehicleProfile.odometer_km` (rejects rollbacks below the current or start reading) and optionally records a vehicle issue (`has_issue` + `issue_note`).
- **Issue & outage handling:** Reporting an issue saves it on `TestChecklist` for the office to review on `/timetable/fleet/<id>/`. Checking **Take vehicle out of service now** also opens a `VehicleOutage` and flags affected future bookings for reassignment.
- **Demo mode:** Toggle **Demo: show checklist** on `/timetable/` (`?demo_check=1`) or click **Demo: unlock checklist** on the checklist page (`?demo=1`) to unlock both stages early — including on a practice lesson when no RTO test is scheduled yet. Entries saved via demo mode are tagged `Demo` on the admin vehicle page. Demo mode only relaxes the timing and slot-type gate; authentication, instructor ownership, free-text ID guards (`clean_free_text`), file-upload rejection, and odometer rollback checks remain enforced.
- **Admin review:** Submitted checklists, odometer deltas (`before → after km`), notes, issues, outage badges, and `Demo` tags appear under **Instructor test checklists & reported issues** on `/timetable/fleet/<id>/`. The official pass/fail RTO outcome is still recorded by the office on the learner’s licence form.

Run the checklist tests with `.\.venv\Scripts\python.exe manage.py test timetable.tests.TestChecklistTests`.

## Fleet and instructor setup

Sign in as `office_demo` and open **Fleet** or **Instructors** from the top navigation or `/home/`. All routes under `/timetable/fleet/` and `/timetable/instructors/` are admin-only (403 for learners and instructors).

| Route | URL | Purpose |
| --- | --- | --- |
| `timetable:fleet` | `/timetable/fleet/` | KPIs, **Choose a vehicle** jump dropdown, Cars/Scooters filter, compliance table, today's teaching minutes, and **Add vehicle** form |
| `timetable:equalisation` | `/timetable/fleet/equalisation/` | Weighted dispatch ranking across daily load, operating cost, fuel efficiency (km/L), odometer wear, service headroom, recent breakdowns, and compliance |
| `timetable:vehicle_detail` | `/timetable/fleet/<id>/` | Switch vehicle dropdown, specs, CMVR Rule 24 checkboxes, Insurance/PUC/Fitness/Road tax expiry dates, mileage & daily cost, **Log service / maintenance**, outage history, instructor test checklists & reported issues, and upcoming lessons |
| `timetable:instructors` | `/timetable/instructors/` | KPIs, **Choose an instructor** jump dropdown, Morning/Evening filter, shifts, vehicle skills, licence dates, today's lessons/minutes, and **Add instructor** form |
| `timetable:instructor_detail` | `/timetable/instructors/<id>/` | Switch instructor dropdown, shift editor (06:00–20:00), synthetic phone, vehicle skills, CMVR Rule 24/27 checklist, licence validity, upcoming leave, and upcoming lessons |
| `revenue` | `/revenue/` | Admin revenue & fleet economics (`?days=1\|7\|30\|90\|all`): billed charges vs collected payments vs unpaid balances, collections by course/mode/charge type, maintenance spend, est. fleet operating cost, net cash estimate, and per-vehicle cost/hr |

### Fleet checks and reminders

- **Fleet forms** — no RC numbers, insurance policy numbers, DL/badge numbers, Aadhaar numbers, or document uploads are stored. Forbidden sensitive keys, file uploads, and ID-like free text are rejected server-side with HTTP 400.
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

## Fuel and fines

Use **Fuel, service & fines** to enter purchases. Increasing odometer readings on different dates give a mileage projection. Plan against the earlier of that projection and the scheduled date. Fine lookup uses the vehicle and local incident time to find a completed lesson. Verify the actual driver independently before confirming attribution.
