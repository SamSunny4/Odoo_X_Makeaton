# Agent B | OpenCode

## Paste this into session B

> Own FirstGear scheduling, lesson credits, instructor progress and breakdown recovery. Read Enhanced_Problem_Statement.md, Implementation_Plan.md, plan/00_Shared_Contract.md and plan/04_Privacy_and_Security.md. Follow plan/02_OpenCode.md. Before the baseline, draft boundary tests in chat only. Then work exclusively in FirstGear-OpenCode, branch fg/opencode, port 8002. Edit only timetable/**. Do not edit shared models, project settings, dependency files, office code or main. Implement your own templates, services, migrations, tests and seed hook. Report checkpoint commits and test results. Use fictional data only.

## 0–2 h | Prepare test cases

Draft expected states for a 45-minute booking, overlap at 07:30, adjacency at 07:45, cancellation at 180 vs 179 minutes, instructor leave, a breakdown with no spare and a stale replacement choice. Once the branch exists, use A's setup instructions and a local database.

## 2–5 h | Book one valid lesson

- Create app-owned `Lesson` with learner, instructor, vehicle, start, end, status and an optional reason for disruption. Put skill, rating and short note on the lesson for this demo. Use protected references, valid time bounds and indexes for schedule lookups. Store one record per booking.
- Add app-owned instructor leave by local day and vehicle outage with opening and optional closing time. Read shift, vehicle type, duration and enrolment only from core. Use explicit server-side form fields.
- Build `timetable:day` for the admin with a date selector, instructor and vehicle filters, pickup, preference, status and a booking form. Display local times. No drag and drop.
- In a short `transaction.atomic()`, load fresh rows, derive end time and validate eligibility. Enforce enrolled status, credit availability, matching type, 06:00–20:00, one complete shift, leave and outages. An overlap exists when `old.start < new.end and old.end > new.start` for any shared learner, instructor or vehicle. Exclude the current booking on a move. Reject backdated new lessons.
- Apply these checks to every schedule write. SQLite uses the baseline immediate transaction mode. Handle a busy database with a retry message outside the transaction. Avoid UI-only checks.

**Gate** · Show one successful booking, three independent overlap failures and an allowed adjacent booking. A failed write leaves the original unchanged.

## 5–9 h | Moves, credits and personal views

| State | Credit effect | Schedule effect |
|---|---|---|
| `booked` | Reserve one | Block all three resources |
| `needs_reschedule` | Hold one, no penalty | Keep learner and unaffected resource held until resolved. Block the failed resource using its leave or outage. |
| `completed` | Use one | Preserve history and actual minutes |
| `late_cancelled` | Use one | Release slot |
| `cancelled` | Release one | Release slot |

- Derive counts from states. Never decrement a separate counter. A move transfers the same reservation. Use a server clock. For a learner cancellation before the start, less than 180 minutes is late. Exactly 180 minutes is timely. A school disruption is always penalty-free. Refuse duplicate or invalid transitions. For this demo a pre-start move keeps its reservation regardless of lead time. The late fee rule applies only to explicit cancellations.
- Give instructors only their own day and required pickup details. Learners see only their own schedule. Build the summary function from the contract. Admin marks leave and sees impacted bookings. Reassign instructors through the same validation service.
- For completed records, preserve skill history. A learner can read their own notes. A currently assigned instructor sees necessary prior progress, without payment details or unrelated records.

## 9–12 h | Make Car 7 the strongest demonstration

1. An instructor reports a breakdown from their own assignment. Admin can also mark a vehicle unavailable. In one transaction record the outage and flag affected upcoming bookings. Show an alert and unresolved list for staff. Repeat reports must not create duplicate incidents.
2. Suggest only available matching vehicles for the whole interval. Order by the day's booked and completed teaching minutes, then vehicle code. Show why the first vehicle is suggested. A candidate is never guaranteed until saved.
3. On confirmation, reload, revalidate the original reservation and all proposed resources, then update the same lesson. If an instructor is also away, require a valid replacement too. With no spare, leave it visibly unresolved. Admin can release it without charging the learner. Do not silently restore a booking when an outage ends.
4. Let only the assigned instructor complete an ended booking with a skill, 1–5 rating and short, ID-free note. Save the outcome and transition exactly once. Show it under `timetable:history`.
5. Seed the contract scenarios. Keep the no-spare case in a separate test fixture. Make a CAR07 lesson appear tomorrow at 07:00 with I01 and an available alternative.

## 12–16 h | Break your own assumptions

- Test conflicting simultaneous writes using separate connections to a disposable file-backed SQLite test database, or demonstrate two sessions submitting the same slot. At most one booking may persist.
- Test 30, 45 and 60 minutes, closing boundary, shift, leave, type, invalid moves, exhausted credits, late cancellation, duplicate completion, stale recommendations and the no-spare case.
- Verify that changing a URL or posted learner, instructor or vehicle cannot authorise another person's action. Deny direct POSTs from a learner.
- Run `manage.py makemigrations timetable`, `manage.py migrate` and `manage.py test timetable` using this checkout's Python. Send paths, migration name, tests and a short reproduction for the incident.

**Cut first** · Extra filters and ranking. Keep conflict checks, safe state transitions and manual replacement. After hour 16 fix only reported defects. Stop edits at hour 18.
