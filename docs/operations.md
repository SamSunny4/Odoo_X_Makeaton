# School operations

[Setup](../README.md#start-a-checkout) · [Registration](registration.md) · [Revenue](revenue.md) · [Architecture](../ARCHITECTURE.md)

## From enquiry to first lesson

1. Submit **Request a callback** on the public page. The office sees a task due today. For a walk-in, use **Learners** to enter a lead and record its source.
2. Search by name or phone. Check the warning for shared numbers. A matching verified registration can reuse the latest unconverted web enquiry from the same browser.
3. Choose **Mark trial requested** and **Book free trial**, or enrol directly. A trial reserves a coach and vehicle without consuming paid credit. Use **Invite student** for an unlinked walk-in.
4. Record the first payment in the learner record. Enrolment automatically creates a default installment schedule (50/50 split for Two-Wheeler/Car courses, full amount for Refresher). The itemised bill separates school and government fees, offers an optional inclusive GST breakup (`?gst=1&rate=18|12|5`), and prints to PDF via the browser dialog.
5. Record pickup time before booking. Choose up to 60 minutes for travel. Increasing it after scheduling requires releasing upcoming bookings first.

## Instructor and walk-in account access

1. Open **Instructors → Add instructor**. Enter a unique mobile number, name, code and shift. For the offline demo use a fictional number like `0000007612`. A profile can exist without a usable number, but login setup requires one. For a walk-in learner, open their office record and choose **Invite student**.
2. Copy the private invitation shown once on the record. Hand it to the recipient privately. It includes the setup address, username and a single-use code valid for 24 hours. No message is sent automatically. An instructor with code `I21` gets username `coach_i21`. A walk-in gets `student_<record ID>`.
3. In a signed-out browser open **Sign in → Activate or recover an instructor or walk-in account**. Enter the invitation, username and phone. Request the verification code and set a personal password. Sign in with the username. In the local demo open a separate browser profile on the same computer and use **Show demo code**. In [Firebase mode](registration.md) the recipient requests an SMS.
4. To replace a lost code, open the record and choose **Replace invitation** or **Issue reset code**. This invalidates the previous invitation and any unfinished setup, clears delivery confirmation, and clears any previous onboarding error. After first verification, Firebase users can recover with their username and verified phone alone. Offline recovery always requires a new invitation. Signed-in users can choose **Change password**.
5. After handing over an invitation privately, open the instructor detail page and choose **Confirm invite delivered** to distinguish **Issued · awaiting delivery** from **Delivered · awaiting activation**. If an invite fails because of a missing phone or unavailable verification mode, the error and attempt timestamp are persisted on the profile and shown in **Instructors → Needs setup** with one-click **Invite / retry**.
6. When an instructor leaves, clear **Active instructor** and save. Login and password access end immediately, pending leave requests are withdrawn automatically, future lessons enter automatic recovery, and any started or in-progress booked lesson routes to the office **Lesson outcomes awaiting review** queue. Changing the instructor’s phone also revokes access. To restore access, activate the profile and issue a fresh invitation. The old password stays disabled.

Existing demo credentials still work until changed. The local demo password files contain initial credentials only. Web-registered students continue using the separate phone-based registration and recovery flow.

## Learner and instructor workflows

### Identify a learner

1. On **Home**, check the portrait and name on the next lesson card. Tomorrow’s list also shows each learner’s photo.
2. In **My schedule** (**Schedule** on phones), open the lesson date. Match the name, pickup location and vehicle with the booking. Use the portrait as a visual aid. If you are unsure, check with the office before pickup.
3. In **Tasks**, use the photo beside the name to select the right lesson before saving notes.

A silhouette can mean there is no photo, the course has ended or the lesson is historical. The office or learner can open **Add or replace photo** on the learner record, select a [suitable portrait](registration.md#passport-photos) and choose **Save photo**. This also works for walk-ins. Refresh the schedule after a replacement.

Instructors have access while they have a booking for that learner marked **Booked** or **Needs rescheduling**. Reassignment ends the previous instructor’s access unless another active booking remains. Instructors cannot open the learner’s other enrolment files.

### Follow a learner’s progress

1. **Home** shows the next lesson, available credits and balance for enrolled students. The completion ring counts completed practice lessons against included and extra credits. A late cancellation uses a credit without adding a completed lesson.
2. **Learn → Road signs** opens [18 illustrated signs](http://127.0.0.1:8000/academy/road-signs/) in three groups. Select a sign to see the driving action. The drawings follow the [Delhi Traffic Police chart](https://traffic.delhipolice.gov.in/sites/default/files/uploads/2021/LITERATURE/NEW-ROAD-SIGNS.pdf).
3. **Learn → Signs quiz** saves a six-question score and gives feedback for each sign. The public Maharashtra mock test is separate. Only enrolled learners can open the full licence guide.
4. **Progress** shows rated skills, completed lessons, instructor notes and the last five signs quizzes from oldest to newest. The change compares the first and last displayed percentages. An empty score means no rating or quiz has been recorded.
5. **Lesson card** (`/academy/lesson-card/<pk>/`) provides a printable digital curriculum card and objective **RTO test readiness** summary combining practical lessons, `Theory · Signs · Simulator` counts (`signs` counts either a recorded road-signs class or a saved quiz), and `SkillMilestone` states (`Not started`, `Practising`, `Confident`, `Test-ready`). Completing a practice lesson or resolving an office outcome as **Taught** promotes matching milestones monotonically (`1–2` → `Practising`, `3–4` → `Confident`, `5` → `Test-ready`; never downgrading). Learners read their own card (read-only), unassigned instructors receive 403, and admins or instructors with an active (`booked` or `needs_reschedule`) booking can update milestones. Withdrawn records are read-only.
6. **Learn** also links to attendance, enrolment documents, the Lesson Card, and parent access.

### Instructor leave

1. Open the **Leave** tab (desktop top bar or mobile bottom bar), **My schedule → Apply for leave**, or **Home → My leave**. Select one full day — or supply an optional **Through date** for a multi-day range of up to 31 days — and optionally add a short reason. Each day creates a separate request.
2. Pending requests leave the timetable active. An instructor can withdraw their own pending request.
3. Office staff open **Instructors → Leave requests** to check affected bookings before approving or declining. Pending requests from deactivated instructors are hidden from the actionable queue and cannot be approved. Approval blocks new bookings and starts a replacement search for future lessons. Lessons already underway stay in place. Declining leaves the timetable active.
4. The office can mark leave directly from **Instructors → Leave requests → Mark leave directly** (approving any pending request for the same instructor and date). Instructors can cancel their own upcoming **approved** leave under **Leave → Approved leave → Cancel leave** (or via **Home → Licence & leave → Cancel leave**), which marks the request **Withdrawn**, removes the leave, and retries affected unresolved lessons. Reversing approved leave from the office (from **Leave requests** or **Instructor detail**) marks the request **Reversed by office** and retries affected unresolved lessons. Instructors can review decisions under **Leave**, and signed-in banners surface pending requests (admin) and recent decisions (instructor).

### Scheduling and training

Choose **My record → Preferred instructor → Save preference** to set a usual instructor. Select **Any available instructor** there to clear the choice; if a saved instructor is temporarily unavailable, keeping the placeholder option preserves the preference. Booking and rescheduling search for the saved instructor first, and only instructors with active portal logins can be assigned through self-service, waitlist, automatic recovery, or admin web bookings. Preferred lesson time accepts **Morning**, **Afternoon**, or **Evening** across public enquiry, chatbox, and voice imports.

- **Learner** — Choose **Book a lesson** on Home. Lessons are booked one slot at a time (a recurring batch / course auto-scheduler is not yet implemented). The next three feasible starts use shift availability, course duration, pickup time (enforced across learner, instructor, and vehicle), vehicle eligibility, teaching skills, and previous assignments. Use **My schedule → Upcoming → Manage lesson** to choose another time or review a cancellation. Moving a lesson keeps the same reserved credit. Cancel at least three hours before the lesson to make the credit available again. Inside three hours, contact the office to move a lesson or acknowledge the one-credit cost to cancel. Returning a credit applies only to the same learner’s lesson balance.
- **Instructor** — Open **Home** for the next assignment, tomorrow’s lessons and the number of unfinished tasks. Choose a date under **My schedule** for the daily list, or expand **Weekly timetable**. On the current day, **Show previous** reveals ended lessons. Past dates show all lessons automatically. If a learner did not attend an ended lesson, open **Tasks → Learner did not attend / needs office review → Send to office review** instead of recording a skill rating.
- **Office** — Open **Timetable → Schedule recovery** for pending replies, urgent follow-ups, **Lesson outcomes awaiting review**, unresolved days, active instructor unavailability blocks, and change history. Office **move** actions (from Timetable or **Slots**) create a **proposal** that preserves the original confirmed booking and official RTO `test_date` until the learner accepts; declining or expiring reverts only the proposal. All office booking/outcome mutations check an optimistic-lock `version` token under a row lock so stale tabs cannot overwrite newer changes. Cancellations show inline confirmation details. **Lesson outcomes awaiting review** supports audited **Taught**, **Learner absent** (`no_show`, consumes 1 practice credit), **Interrupted** (free replacement), and **Release without charge** decisions.

### Automatic recovery

- Approving leave, reporting a full breakdown or changing a profile triggers a search for eligible cover. For a late or absent instructor, select **Instructor absent or late** on the affected lesson and verify that teaching has not begun. This also records an `InstructorBlock` for that slot so the coach cannot be re-booked until **Return to duty** is clicked. Use full-day leave if the instructor will miss other lessons.
- Leave, outage, and breakdown actions run atomically with replacement logging so a lock failure cannot commit a disruption without recording its recovery deadline and event.
- The search checks the original time first and keeps the original vehicle when eligible. It considers active portal login, saved instructor, original instructor, practice history, shift, pickup buffer, instructor blocks, licence, vehicle documents and existing/proposed bookings. If needed, it tries later times that day, then the next seven days. RTO test offers keep the original time. The office handles other test changes.
- Replacement offers reserve the same lesson. **My schedule** shows the proposed booking and the reply deadline. Accepting confirms the slot (and updates `LicenceRecord.test_date` only upon acceptance for tests). Declining or missing the deadline releases a mandatory replacement without charge (and clears a stale pending `test_date` when no other test booking remains) or reverts an optional office move proposal while keeping the original booking. Proposals also expire as soon as the original lesson starts. A new disruption invalidates the old reply. Learners without an active account can reply by phone; office staff record that decision in the pending list.
- Pending offers show **Uncontacted**, **No answer (N)**, or **Reached (X of Y)** based on logged call attempts; unanswered calls stay flagged as **Unreached learners before offers expire** in the live alert banner.
- Unresolved lessons retry every minute and release without charge after 24 hours or at the original future start, whichever comes first. Interrupted lessons have 24 hours. Closing an open-ended **or** timed outage, returning an instructor to duty, or reversing leave retries affected unresolved lessons immediately. Existing offers and accepted changes stay in place. **Retry this day** only processes the listed lessons on that date.
- **Practice waitlist** lets learners opt into a day (warning if they currently have 0 available credits). When a practice slot opens through cancellation **or a committed move**, the first eligible learner with available credit, an active-login coach, no active (`booked` or `needs_reschedule`) practice booking that day and a compatible lesson length gets an offer. Joining uses no credit. An offer reserves one credit and removes that day’s entry. Declining passes the slot on if another learner qualifies.
- Notifications and history are in the portal (covering schedule changes, weather holds, unreached urgent offers, pending leave requests, vehicle/checklist issues, overdue outcomes, callbacks, overdue installments, instructor tasks, and leave decisions). The office sees flags for two or more disrupted lessons per instructor in 30 days. No SMS or email is sent.
- Local `runserver` runs the check every minute. In deployment run **one** `python manage.py recover_schedule --watch` worker alongside the web server, or schedule `python manage.py recover_schedule` once per minute. Apply migrations first. The worker must run for unattended retries, weather checks and deadline releases.

### Training notes and vehicle issues

1. During a practical lesson or trial, open **My schedule → Training notes**. Enter observations, optionally select a skill and press **Save draft**. Save before leaving the page. A draft is visible only to the assigned instructor who wrote it.
2. After the lesson, open [Tasks](http://127.0.0.1:8000/timetable/tasks/) and review the saved text. Confirm the skill and a rating from 1 to 5. **Save completion** snapshots the instructor’s current hourly rate on the lesson for stable historical payroll, retries matching any previously unmatched traffic fines for that vehicle and time window, shares the final note in the learner’s progress history, and removes the draft. The next unfinished lesson opens automatically.
3. Use **Report vehicle issue → Send issue to office** on a booked or completed lesson for a fault that needs review. Bookings stay in place. The office opens **Fleet → Vehicle issues awaiting review** (which includes both lesson `VehicleIssue` reports and unreviewed `TestChecklist` issues), chooses the vehicle and selects **Mark as reviewed** / **Mark issue reviewed**. The report stays with the original vehicle even after reassignment.
4. To remove a vehicle from service, use **Report vehicle issue → Full breakdown** on an upcoming or active booking, or open **Fleet → Vehicles & availability → Vehicle availability & outages** (`/timetable/fleet/#availability`). A full breakdown (`ends_at=None`) or later end time upgrades an existing shorter timed outage and flags newly affected lessons. Active open-ended and timed outages can be closed early from **Fleet** and **Vehicle detail** (the **Timetable** shows a compact status summary linking to both). Do not enter phone numbers or IDs in notes or reports.

### Weather holds

FirstGear checks booked lessons against the [Open-Meteo hourly forecast](https://open-meteo.com/en/docs) for Pune. The forecast represents the city, not individual pickup routes. It does not establish that a route is safe. Check actual local conditions and official restrictions before deciding whether a class can proceed.

| Forecast signal in any hour overlapping the lesson | Default trigger |
| --- | --- |
| Thunderstorm or thunderstorm with hail | WMO code 95, 96 or 99 |
| Storm risk | Heavy precipitation code 65, 67 or 82, or gusts at least 60 km/h |
| Low visibility | Fog code 45 or 48, or visibility below 1,000 m |

These are app defaults. Set `FIRSTGEAR_GUST_KMH` and `FIRSTGEAR_VISIBILITY_M` to positive whole numbers in the server environment and restart to adjust them. Forecast data covers seven days. Successful requests are cached for ten minutes. A failed request is retried on demand after one minute. Set `FIRSTGEAR_WEATHER=off` for disconnected demos.

- **Instructor or admin** — Open the affected day, select the alert, check local conditions and tick the confirmation before selecting **Allow this class**. An instructor can allow only an assigned lesson. An admin can allow any affected booking. The app records the account, role, time and conditions. A change to the lesson version or alert text requires another review. Choose **Revoke approval** (version-checked) to re-impose the hold if conditions worsen.
- **Learner** — Check the schedule for **Weather hold** or **Class allowed**. Learners cannot override a hold. The forecast warning remains visible after approval.
- **While on hold** — Live training drafts and test checklist submissions are paused. Within three hours before the start, the worker searches for a replacement unless staff already approved the current conditions. Replacement searches skip known hazardous times. Started lessons require staff review.
- **Missing data** — The schedule flags unavailable or incomplete forecasts. Known hazards in partial data still trigger holds. Missing data alone leaves bookings usable and requires a manual weather check. No automatic cancellation occurs.

Signed-in screens poll for schedule changes, including weather alerts for today and tomorrow. Open the linked schedule to see the latest decision. These are in-app notices. No push, SMS or email is sent.

## Licence and teaching

- **Public mock test** — Six questions adapted from the [Maharashtra question bank](https://transport.maharashtra.gov.in/Site/Upload/Pdf/Question-Bank-English.pdf) are scored without sign-in. The full guide adds explanations and six revision exercises after confirmed enrolment. Public attempts do not affect the learner record.
- **Learning centre** — The separate road signs quiz saves scores. Readiness averages each skill’s ratings on a percentage scale, then gives equal weight to the practical average and latest quiz. The report suggests two weaker skills. It is a study aid. Staff can record attendance for theory, road signs and simulator sessions.
- **Family progress** — Either the learner or office staff (via the learner’s **Learning centre → Parent access** or the **Parent link** shortcut on the office record) can create, replace, or revoke a seven-day link. Anyone holding it can read scores and recommendations. In loopback mode, use another browser on the same computer. New links are blocked after withdrawal.
- **Documents** — Use only fictional samples. The office and the learner may access files. Assigned instructors can view the passport portrait only. Learners can type an enrolment acknowledgement. The local database stores the files and signature without additional encryption or malware scanning.
- **RTO test** — After the office records the licence issue date, enrolled Car + Licence learners can open **My record → Reserve familiar test car**. An advisory **Test readiness** banner (non-blocking) summarises remaining lessons, classroom/simulator requirements, and `Test-ready` milestones with a link to the printable **Lesson card**. Choose a school instructor and a car from completed practice lessons. If the requested pairing is unavailable, the search prioritises the chosen car, then other familiar cars. Review substitutes before confirming. The school reserves the vehicle and instructor for the course duration without using a lesson credit. Confirm the RTO appointment separately. Staff record the result after the slot ends. A failure or absence creates a callback. A pass opens a review and refresher offer.

### Instructor test checklist & post-test vehicle check-in

Instructors have a dedicated **Test notes & vehicle check-in** screen at `/timetable/lessons/<lesson_id>/test-check/` (`timetable:test_check`), linked from **My schedule** and **Tasks**. Regular training notes do not record the odometer.

- **Timing gates (normal mode):**
  - **Before the test** (`now < start`): checklist is locked until the test begins.
  - **During the test** (`start ≤ now < end`): unlocks **1. During test · Checklist & notes** (6 vehicle & safety checkboxes, 4 driving test maneuver checkboxes, and short `notes`). Saving notes does not require an odometer reading.
  - **After the test** (`now ≥ end`): unlocks **2. After test · Vehicle odometer & issues**. Submitting advances `VehicleProfile.odometer_km` (rejects rollbacks below the current or start reading) and optionally records a vehicle issue (`has_issue` + `issue_note`).
- **Issue & outage handling:** Reporting an issue saves it on `TestChecklist` for the office to review on `/timetable/fleet/<id>/`. Checking **Take vehicle out of service now** also opens a `VehicleOutage` and flags affected future bookings for reassignment.
- **Demo mode:** Select **Preview test checklist in demo mode** on `/timetable/` (`?demo_check=1`) or click **Demo: unlock checklist** on the checklist page (`?demo=1`) to unlock both stages early — including on a practice lesson when no RTO test is scheduled yet. Entries saved via demo mode are tagged `Demo` on the admin vehicle page. Demo mode only relaxes the timing and slot-type gate; authentication, instructor ownership, free-text ID guards (`clean_free_text`), file-upload rejection, and odometer rollback checks remain enforced.
- **Admin review:** Submitted checklists, odometer deltas (`before → after km`), notes, issues, outage badges, and `Demo` tags appear under **Instructor test checklists & reported issues** on `/timetable/fleet/<id>/`. The official pass/fail RTO outcome is still recorded by the office on the learner’s licence form.

Run the checklist tests with `.\.venv\Scripts\python.exe manage.py test timetable.tests.TestChecklistTests`.

## Fleet and instructor setup

Sign in as `office_demo` and open **Fleet** or **Instructors** from the top navigation or `/home/`. All routes under `/timetable/fleet/` and `/timetable/instructors/` are admin-only (403 for learners and instructors).

| Route | URL | Purpose |
| --- | --- | --- |
| `timetable:fleet` | `/timetable/fleet/` | KPIs, **Vehicle availability & outages** (`Mark unavailable` / `Close outage`), **Choose a vehicle** jump dropdown, Cars/Scooters filter, compliance table, today's teaching minutes, and **Add vehicle** form (sub-tabs: **Vehicles & availability** · **Equalisation** · **Fuel, service & fines**) |
| `timetable:equalisation` | `/timetable/fleet/equalisation/` | Weighted dispatch ranking across daily load, operating cost, fuel efficiency (km/L), odometer wear, service headroom, recent breakdowns, and compliance |
| `timetable:vehicle_detail` | `/timetable/fleet/<id>/` | Switch vehicle dropdown, specs, CMVR Rule 24 checkboxes, Insurance/PUC/Fitness/Road tax expiry dates, mileage & daily cost, **Log service / maintenance**, outage history, instructor test checklists & reported issues, and upcoming lessons |
| `timetable:instructors` | `/timetable/instructors/` | KPIs, **Choose an instructor** jump dropdown, Morning/Evening filter, shifts, vehicle skills, licence dates, today's lessons/minutes, and **Add instructor** form (sub-tabs: **Directory** · **Leave requests**) |
| `timetable:leave_requests` | `/timetable/leave/requests/` | Admin **Mark leave directly**, pending approval queue with affected-lesson counts, approved leave reversal, and instructor self-service leave apply/withdraw/cancel |
| `timetable:instructor_detail` | `/timetable/instructors/<id>/` | Switch instructor dropdown, shift editor (06:00–20:00), synthetic phone, vehicle skills, CMVR Rule 24/27 checklist, licence validity, upcoming leave, and upcoming lessons |
| `revenue` | `/revenue/` | Admin revenue & fleet economics (`?days=1\|7\|30\|90\|all`): billed charges vs collected payments vs unpaid balances, collections by course/mode/charge type, maintenance spend, est. fleet operating cost, net cash estimate, and per-vehicle cost/hr (sub-tabs: **Overview & charts** · **Collections & dues**) |

### Fleet checks and reminders

- **Fleet forms** — no RC numbers, insurance policy numbers, DL/badge numbers, Aadhaar numbers, or document uploads are stored. Forbidden sensitive keys, file uploads, and ID-like free text are rejected server-side with HTTP 400.
- **Vehicle reminders:** flags active outages, expired or ≤30-day **Insurance / PUC / Fitness / Road tax**, missing CMVR Rule 24 checks (dual-control pedals for cars, red `L` plates, school branding, RC checkbox), periodic service overdue or due within 500 km / 14 days, and repeated breakdowns (≥2 outages in 30 days).
- **Maintenance logs:** logging a `periodic` or `fitness_prep` entry in `ServiceLog` automatically advances `odometer_km` and `last_service_km`, and clears or updates `next_service_due` when covered by the service date. Rolling `odometer_km` below recorded service/fuel/checklist history on the vehicle detail form requires ticking **Confirm odometer correction**. Costs are parsed strictly as integer paise.
- **Booking eligibility** — Use active profiles, an active portal login (enforced across web booking, slots, waitlist, and automatic recovery), a verified instructor licence valid for the lesson date, a matching teaching skill and current vehicle insurance. Cars require dual controls. Entered PUC, fitness and road-tax dates must cover the lesson. Shift shrinking also protects each upcoming lesson’s `pickup_minutes` buffer. Mark a breakdown, instructor block, or leave to flag existing bookings for reassignment.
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

## Fuel, fines, and payments

Use **Fuel, service & fines** (`/academy/operations/`) to enter purchases and fines. Each submission includes a `request_key` to guard against accidental duplicates. Fuel readings are validated against both fuel and service odometer logs, and two or more increasing fuel readings across distinct dates recalculate `VehicleProfile.avg_kmpl`. Plan maintenance against the earlier of the mileage projection and the scheduled date. Fine lookup matches completed lessons automatically at creation time **and** when lessons are later completed; staff can also click **Retry match** or **Reset to unconfirmed**. Verify the actual driver independently before confirming attribution.

Online student checkouts via **Pay balance online** record `Payment.status="demo"` (simulated only) and never reduce balances, collections, revenue totals, or installment progress. Older simulated `lpy-` payments are reclassified automatically by migration `office.0008`. Office staff can reverse mistaken confirmed payments (**Reverse payment**) or void charges (**Void charge**) with a required audit reason; voiding an unused add-on decrements `added_credits`.

### Installment schedules and optional GST breakup

- **Default plans:** Enrolling a learner creates `Installment` milestones once (retrying enrolment never duplicates them): **Car Learner** / **Car + Licence** split 50% on enrolment and 50% due in 14 days (before Lesson 10); **Two-Wheeler** splits 50% on enrolment and 50% due in 14 days (before Lesson 5); **Refresher** creates one 100% milestone due on enrolment. Odd paise are split exactly so milestones sum to the total.
- **Allocation & overdue triggers:** Confirmed payments only allocate FIFO in due-date order. A milestone with a remaining balance is flagged **Overdue** when `due_date < today` **or** its optional lesson gate is reached (`completed >= before_lesson - 1` or `used >= before_lesson`). Otherwise it displays **Due today**, **Partial**, **Upcoming**, or **Paid**.
- **Admin management & alerts:** On an active enrolled learner’s office record, staff can **Generate default plan**, **Add milestone** (label, positive INR amount, due date, optional lesson #), or **Remove** a milestone (`POST /office/learners/<learner_id>/installments/`). Overdue totals surface on **Collections**, admin **Home → Payments**, and the live admin banner (**Installments overdue**).
- **Optional inclusive GST breakup:** On `/academy/statement/<pk>/`, toggle **Show GST breakup** (`?gst=1&rate=18|12|5`) to display an informational inclusive split separating taxable school services (`initial`, `extra`, `refresher`, `school` → base + CGST + SGST in exact integer paise) from exempt government fees (`gov`). Stored invoice totals and payment balances are unchanged.

### Admin fees & credits settings

Open the top-right **Settings** gear menu (admin only) and select **Fees & credits** (`/office/settings/`):

- **Course fee structure & default credits:** Modify each course's label, default lesson credits (`1–200`), lesson duration (`15–240` min), fee (`₹`, stored in integer paise), and inclusions. Each row shows the live effective **₹ / credit** rate. **Reset defaults** clears DB overrides back to `core/courses.py`. Existing billed `Charge` rows are preserved; new fees apply to future enrolments and add-ons, and updated default credits apply dynamically across booking, lesson cards, landing page, and the AI snapshot cache.
- **School-wide rules:** Configure the **Extra practical lesson fee (`₹`)** and **Free cancellation window (`0–48` hours)**.
- **Learner credit control:** Adjust any active enrolled learner’s credits either by relative **Add / Deduct (`+/-`)** or **Set exact available count** (with an optional reason note), or use the one-click **`+1`**, **`+2`**, **`+5`**, **`−1`** buttons on each row. All updates run atomically with `select_for_update()` and prevent negative added or available balances.

## Course completion and withdrawal

In **Learners**, open the student’s record and expand **Complete course or record withdrawal**. Choose **Course completed** for early completion or **Student quit** for withdrawal. Check the confirmation (which previews active lessons, waitlists, open callbacks, and share links) and select **Close course and delete photo**. Only the office can perform this action.

The system immediately deletes the passport photo from the active database, clears waitlist entries, and revokes any active parent share link. On **withdrawal**, it also cancels future bookings without charge, routes any in-progress lesson to office outcome review, closes open callbacks, and blocks new bookings, enrolment, extra charges, fee additions, document edits, share creation, password recovery, and the full licence guide. On **completion**, closed courses block new practice bookings until the office adds an extra/refresher credit (which explicitly reopens a `completed` course so repeat Refresher lessons work cleanly). Withdrawn learners’ unpaid balances are tracked separately from active outstanding totals. Other enrolment documents, lesson history, and confirmed payments stay on record. The original intake stage remains available for historical reporting.

| Event | Effect on the passport photo |
| --- | --- |
| Final Car Learner, Two-Wheeler or Refresher credit used | Deleted when the last credit is consumed, including any extra credits. A late cancellation can consume the final credit. |
| Final Car + Licence practice lesson | Kept for the test. A failed or missed test also keeps the photo for a retest. |
| Office records a pass | Deleted when the result is saved. |
| Office confirms early completion or withdrawal | Deleted immediately, even if reservations remain. |

A reserved credit still counts as unused. Booking the last lesson or cancelling it in time does not delete the photo. A closed course cannot accept a replacement photo.

See [photo requirements](registration.md#passport-photos). The licence checklist’s **Photo seen** field records an office check and does not store an image.
