# FirstGear hackathon review

19 December 2026 · Working tree based on `a7fbef4` · [Original brief](../ProblemSatement.md)

**Lead with the breakdown.** A coach reports a failure, the office saves the lesson, and the learner keeps the same time and credits. Make the replacement trustworthy, show how the learner hears about it, then invite a judge to try a conflicting booking.

**Before presenting** check the date in the instructor's schedule. The local seeded CAR07 lesson was set for **20 December at 07:00 IST**. At or after the start, the current same-time replacement fails. After the end, reporting a new breakdown on that lesson also fails. Running `seed_demo` again preserves the existing row. Use a fresh disposable demo database or book a future CAR07 lesson with I01 and Demo Learner, within the 06:00–13:00 shift. Check that the car has no open outage. Keep the three roles signed in using separate browser profiles.

## What to fix first

The following behaviours were reproduced using fictional records in an isolated SQLite database. The fixes and acceptance checks are proposals.

| Priority | Observed behaviour | Implementation and acceptance check |
|---|---|---|
| 1 | Booking accepted an inactive coach, an inactive car, a car without dual controls and a scooter lesson with a car-only coach. A car with expired insurance was still suggested. | Use one eligibility check for suggestions, booking, moves and confirmation. Check both profiles on the lesson date. Exclude incompatible resources before ranking. Decide how to handle missing documents explicitly. Changing eligibility between suggestion and confirmation must block the save. [Scheduler](../timetable/services.py#L97) · [Ranking](../timetable/fleet.py#L788) |
| 2 | Yesterday's uncompleted booking could be moved to tomorrow. A disrupted lesson one minute into its slot could not be reassigned or moved to a later time directly. | Lock ordinary moves after the original start. Give the office an explicit school rebooking path for disrupted lessons, including a new time. Preserve the original incident and a single reservation. Test before, at and after start. [Move and recovery](../timetable/services.py#L185) |
| 3 | After CAR07 became CAR03, the learner still saw the breakdown text. There is no recorded learner acknowledgement. | Keep staff notes in incident history. Show a resolved change such as “Your 7 AM pickup is confirmed in CAR03. Your credits are unchanged.” Add an in-app acknowledgement and an office list of people still needing a call. [Learner view](../timetable/templates/timetable/learner_day.html) · [Resolution](../timetable/services.py#L227) |
| 4 | Submitting “Request a callback” created a learner and **zero callback tasks**. Registering with the same fictional phone then produced two learner records. | Create the enquiry and a due callback together, with a submission key to prevent retries. After verification, flag possible matches for staff review. Shared family numbers make automatic merging risky. Preserve source, history and payments. [Intake](../office/views.py#L383) · [Registration](../office/views.py#L217) · [Queue](../office/services.py#L498) |
| 5 | A ₹100 payment dated tomorrow raised the last-seven-days collections by ₹100 today. | Reject future settlements or track scheduled payments separately. Apply both ends of the date range to charges, payments and costs. Test yesterday, today and tomorrow. [Payments](../office/services.py#L252) · [Revenue](../office/services.py#L534) |
| 6 | A licence form accepted a pass with neither issue nor test date. Recording a retest can overwrite the first result. | Require dates for outcomes. Apply the brief's eligibility window before confirming a test. Store one row per attempt with vehicle and date. A fail followed by a pass must remain a first-attempt failure. [Form](../office/forms.py#L186) · [Record](../office/models.py#L25) |
| 7 | Of ten seeded instructors, only I01 had a login. Creating an instructor adds a roster entry and profile without an account. | Add account provisioning or linking. Demonstrate a second coach receiving a reassignment, reading earlier notes and completing the lesson. [Roster](../core/management/commands/seed_demo.py#L27) · [Creation](../timetable/fleet.py#L633) |
| 8 | An admin timetable request issued 20 SQL queries with zero unresolved lessons, 56 with one, and 560 with 15 spread across dates. | Load workloads, busy intervals and outages in batches. Limit the default recovery list to relevant dates with a visible total. Add a query-count regression test. These counts measure database calls, not elapsed time. [Board](../timetable/views.py#L95) · [Suggestions](../timetable/services.py#L520) |

## What the original brief still needs

| Scenario | What works | What to implement next |
|---|---|---|
| First call | Multiple lead sources, trial status, office enrolment, document checklist and blank Form 2 | Scheduled no-credit trial, linked account for walk-ins, phone signature and protected document collection. Keep real documents out of the demo. |
| Morning rush | Day and week schedules, overlap checks, shifts, leave, credits and late cancellation | Learner availability search, booking, moves and cancellation with a credit preview. Add day-before reminders, pickup travel buffers and preference matching. |
| Teaching | Skill, rating, notes and progress history | Practice quizzes and readiness, authorised parent access, theory and simulator attendance. |
| Test day | Date calculations, alerts and one current result | Reserve the most-practised eligible car against ordinary bookings. On failure offer extra lessons and a retest. On pass queue a review request and next course. |
| Fleet | Service logs, document reminders, usage ranking and outages | Actual fuel purchases, fine lookup by vehicle and time, confirmed driver history and repeated breakdown trends. A scheduled lesson alone cannot prove who drove. |
| Owner | Charges, instalments, extras, unpaid balances and estimated fleet costs | Today and period-specific course totals, enquiry conversion, first-attempt pass rate, CSV export, instructor hours and pay, itemised bills with GST and separate government fees. |

## Best next feature if time permits

**Offer the next three feasible slots.** Reuse the same availability logic for office recovery and learner self-service. For a fixed-time request, filter by shift, leave, teaching capability, course duration, vehicle eligibility, outages and overlapping lessons. Prefer the usual coach and vehicle where possible, then rank by workload and cost. Recheck inside the save transaction.

Use the brief's 15-person rush to show why this matters. With the seeded five morning instructors and one absent, at most four simultaneous one-to-one car lessons can start at 07:00, assuming all four are eligible and available. Offer later starts to the remaining eleven. Show alternatives as proposals until confirmed. Keep any unplaced learner visible. This is a proposed demo scenario, not a measured result.

## Two-minute judging walkthrough

| Time | Action | Evidence |
|---|---|---|
| 0–15 s | “It's 6:15 AM. Car 7 won't start. Can we keep the 7 AM pickup?” Open the future booking. | Show the assigned coach, car, ₹3,750 balance and credit counts. |
| 15–40 s | Report the breakdown as I01. Refresh the office board. | One affected lesson appears. Explain the suggested spare using its displayed workload and cost. |
| 40–70 s | Confirm the replacement. Refresh the coach and learner schedules. | Same time and lesson, new car. On a fresh seed the top choice was CAR03. The learner kept 7 available, 2 reserved and 11 used. |
| 70–95 s | Try the replacement car at 07:30 for Demo Peer and I02. | The overlapping vehicle is rejected. Use the corresponding 30-minute offset if you changed the demo time. |
| 95–120 s | Complete the earlier pending lesson with a reverse-parking note. Open learner progress. | One new note, 12 used and 8 unused on a fresh seed. Explain what happens without a spare. |

**No-spare fallback tested.** With all cars unavailable, the reservation remained unresolved. School release returned one available credit and left used credits unchanged. Capture a short backup recording of this branch in a separate demo database. Avoid changing all cars in the live presentation.

## Submission checks

- [Odoo's event page](https://hackathon.odoo.com/event/odoo-x-make-a-ton-9-0-kochi-hackathon-2026-40/register) lists dynamic data, responsive design, robust validation, intuitive navigation and shared Git work as must-haves. It also encourages local operation and understanding any AI-generated code. These priorities are my recommendations. The page gives no numerical scoring weights.
- Git showed 19 commits under one author on the reviewed branch. If working as a team, have each contributor own and commit real changes under their own account. Verify the five existing uncommitted UI files are included if intended.
- Rehearse at phone width and without internet. The Django app can run locally. Offline OTP is simulated. The [chatbox](../chatbox/README.md) and [voice notebook](../ai_calling/README.md) are separate prototypes. Only demo them as integrated once a confirmed lead reaches the actual office queue.
- Django checks passed and no migration changes were detected. The repeat full run had **87 of 96 passing**, 8 failures and 1 error. All nine passed in an isolated rerun with only the test inputs and expected wording updated in memory. Add a valid gender to positive registration fixtures, use `Morning` for the dropdown and update the WhatsApp text assertion. Keep negative tests meaningful by changing one invalid field at a time. The checked-in tests remain unchanged.
- Before submission run `.\.venv\Scripts\python.exe manage.py test` and rehearse the [three-session recovery test](../integration_tests/test_demo.py#L129). The first run reported transient missing Django templates. They were readable on recheck, and those errors did not recur. No live SMS, telephony or browser layout was verified in this review.
