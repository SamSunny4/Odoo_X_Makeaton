# FirstGear Driving School — Enhanced problem statement

**One builder · 20 hours total · Working demo**

FirstGear in Pune takes in about 120 learners a month. Its 10 instructors share 12 dual-control cars and 6 scooters. When a car breaks down at 6:15 AM, the office has to work out who is affected, find a replacement and tell everyone before pickup. Today that means checking a whiteboard, making calls and hoping nobody else books the same car.

**The goal is to keep one reliable school timetable.** A learner's enquiry, course, lessons, progress, licence dates and payments should stay connected even when their instructor or vehicle changes.

**The strongest demo is “Car 7 won't start.”** Show the affected lessons, suggest a suitable replacement, let the office confirm it and show the change in the learner and instructor views. This combines your whiteboard, damage reporting and vehicle balancing ideas in one incident.

### Scope at a glance

- **Build around the timetable.** Enrol a learner, book a lesson, handle a breakdown and record progress.
- **Keep supporting features small.** Show licence warnings, payment balances and a simple course page.
- **Keep 4 of the 20 hours for testing and fixes.** Learner self-booking is the first feature to reconsider if more time becomes available.

## 1. What your notes missed

Your notes identify who needs a screen. The original brief also describes decisions each person must make. This comparison covers the full brief. Section 3 defines the smaller demo.

| Your idea | What the original brief adds |
|---|---|
| Landing page and enquiries | Capture calls, walk-ins and WhatsApp leads too. Follow up, offer a trial, convert without retyping, collect ID, address proof and photos once, and get a phone signature. Staff need searchable learner history. |
| Student login and schedule | Learners want to find free slots, book, move and cancel lessons, see remaining lessons and get a reminder the day before. Pickup and a woman instructor may be requested. |
| Admin timetable and leave | Enforce opening hours, different lesson lengths, shifts, leave, vehicle type and availability. Prevent overlapping bookings and handle lessons already affected by an absence. |
| Instructor timetable | Record skills and ratings after each lesson on a phone. A replacement instructor needs that history. A paying parent needs an authorised progress view. |
| Licence help | Track documents, learner's licence dates, test eligibility, expiry, practice-test readiness, the familiar test car, failures, extra lessons and retests. After a pass, ask for a review and offer another course. Renewal enquiries are an addition of your own. |
| Damage reports and maintenance | Alert the office, recover bookings and inform learners. Track vehicle papers, insurance, service dates, fuel, repeated breakdowns and who was driving when a fine occurred. |
| Revenue page | Separate charges, collections and balances. Cover instalments, payment methods, extras, refreshers, licence services, GST bills, government fees and instructor pay for hours taught. |
| Owner dashboard | Show daily, weekly and monthly results by course, costs per vehicle, first-attempt pass rate and enquiry conversion. Allow sharing or export. |

## 2. Course rules to preserve

| Course | Price | Practical lessons | Other inclusions |
|---|---:|---|---|
| Two-Wheeler | ₹3,500 | 10 × 30 min on a scooter | Road signs class |
| Car Learner | ₹7,500 | 20 × 45 min in a dual-control car | Home pickup, theory and 4 simulator sessions |
| Car + Licence | ₹10,500 | Same as Car Learner | All Car Learner benefits, forms, RTO test booking and school car on test day |
| Refresher | ₹700 per lesson | 60 min for a licence holder | Pay per lesson |

The demo displays all inclusions and schedules practical lessons only. The brief gives **₹450** as an example extra-lesson price. Keep it separate from the ₹700 refresher rate.

## 3. What must work in 20 hours

Use three demo accounts with one shared set of records. The admin also handles office and owner tasks. Use a single school, sample data and simple forms. The following are the acceptance criteria.

### A. Enquiry to enrolment

- **Public page** — Show the courses, prices and a short enquiry form. Let staff enter offline enquiries and record the source.
- **Learner record** — Keep name, phone, course interest, learner's licence status, preferred time, pickup address and instructor preference. Search by name or phone.
- **Conversion** — Move an enquiry to trial requested or directly to enrolled. Reuse the same details and show document checkboxes. A trial request can be recorded without using a paid lesson.

### B. Shared daily timetable

- **Admin** — See lessons for a selected day, filter by instructor or vehicle, and book, move or cancel a lesson. Use a simple table. Show learner, time, instructor, vehicle and status.
- **Staff and fleet** — Start with the school's sample roster. Let the admin mark instructors on leave and vehicles out of service. Flag affected bookings for reassignment. Defer full staff and fleet registration screens.
- **Learner** — See their own next lesson, pickup details, remaining lessons and balance. The office handles booking changes in this version.
- **Instructor** — See their own day, record outcomes and report a breakdown from a phone.
- **Booking rules** — The entire lesson must fit within 6 AM–8 PM and the instructor's shift. Block leave, unavailable vehicles, wrong vehicle types and any overlap for the instructor, vehicle or learner. Check again when saving a move. Display pickup and instructor requests for staff to confirm manually.
- **Lesson count** — A booking reserves a lesson. Completion uses it once. Cancelling **less than 3 hours** before the start uses it too. At exactly 3 hours or earlier, release it. A school breakdown never costs the learner a lesson. When credits run out, flag an extra lesson for staff to charge.

### C. Standout feature — recover from a breakdown

1. The instructor reports Car 7 as unavailable. The office sees an alert and the list of upcoming affected lessons.
2. For each lesson, show only working vehicles of the right type that are free for the full time.
3. Suggest the one with the fewest scheduled teaching minutes that day. Show the minutes so staff can see why it was suggested.
4. The admin confirms each change. Recheck availability, update the existing lesson and show the new vehicle in both personal schedules.
5. If no vehicle fits, mark the lesson **Needs rescheduling**. Keep it visible until resolved. The office contacts the learner manually.

This is a small version of your vehicle equalisation idea. Daily minutes are easy to explain and already available in the timetable. They do not measure fuel efficiency or maintenance needs.

### D. Progress, licence and money

- **Progress** — On completion, save a skill, a rating and a short note. Show the history to the learner and the next instructor. For example, “Reverse parking needs practice. Steering is consistent.”
- **Licence** — Record document status, learner's licence issue date, test date and result. Show the earliest test date at issue + 30 days and expiry at issue + 6 calendar months. Flag early tests and licences expiring within 14 days or already expired. The first two intervals come from the brief. The 14-day warning is a demo choice.
- **Payments** — Record course or per-lesson charges, manual extras and dated cash, card or UPI payments. Show total charged, total collected and balance due per learner. Give the owner a list of unpaid balances and collections by course. Label these as collections, since costs and taxes are outside the demo.

## 4. What fits the time limit

These are effort estimates for deciding scope, assuming a familiar framework with built-in sign-in and basic forms. They assume a local demo with fictional records. There is no production rollout in this estimate.

| Capability | Hours |
|---|---:|
| Demo accounts, sample records and shared navigation | 2 |
| Course page, enquiry form and enrolment | 2 |
| Daily timetable, personal schedules, conflict checks and lesson counts | 5 |
| Breakdown reporting and replacement suggestion | 2 |
| Lesson notes and progress history | 1.5 |
| Licence dates, status and warnings | 1.5 |
| Payments, balances and owner totals | 2 |
| Testing, fixes and demo rehearsal | 4 |
| **Total** | **20** |

**If time gets tight**, use a fixed list of available replacements without ranking, show individual balances without the owner breakdown by course, and keep the landing page to a course table and form. Protect conflict checks, correct lesson counts and the breakdown recovery flow.

## 5. What to save for later

**Original requirements left open by the 20-hour limit**

- Learner self-booking and rescheduling, automated reminders, live notifications, trial scheduling and online signatures or file uploads.
- Parent access, theory and simulator scheduling, mobile practice tests and readiness scores.
- Test-day vehicle reservation, automatic retest follow-up, review requests and next-course offers.
- Vehicle documents, insurance and service reminders, fuel and cost logs, fine attribution and recurring breakdown reports.
- GST invoices, government fee separation, instructor payroll, time filters, pass and conversion rates, and report exports.

**Your additional ideas**

| Idea | Decision |
|---|---|
| Maintenance suggestions and cost-aware vehicle balancing | Keep the daily usage rule now. Add mileage, service history, fuel and repair costs once the school has usable records. |
| AI call centre and locally hosted chatbot | Defer both. A useful future assistant could answer course questions and capture a lead for staff follow-up. Voice handling and local model setup would compete with the booking demo. |
| Portfolio and licence renewals | Use the course page as the public introduction. Add a gallery, testimonials or a dedicated renewal service later if these are what the school wants. |

## 6. How to tell whether the demo works

| Try this | Expected result |
|---|---|
| Convert a trial enquiry into Car Learner and record ₹3,750 paid. | One learner record, 20 lessons and ₹3,750 outstanding. |
| Book Car 7 from 7:00 to 7:45 AM. Try the same car or instructor at 7:30. | Both conflicts are rejected. A 7:45 start is allowed if everything else is free. |
| Report Car 7 broken in two scenarios, one with a spare car and one without. | Everyone sees the reassignment or a visible unresolved lesson. No credit is lost. |
| Cancel a 10 AM lesson at 7 AM, then repeat on another day at 7:01 AM. | The first credit is returned. The second is used. |
| Complete lesson 12 of 20 and change instructors. | The new instructor sees the skill note. Eight lessons remain if no other credits were used. |
| Enter a test date 29 days after licence issue, then 30 days after issue. | The early-date warning appears only for the first date. |

---

Based on [the original brief](ProblemSatement.md) and [your enhancement notes](enhanced_probstatement.txt). The feature priorities, demo assumptions and time estimates are recommendations. Implementation planning is a separate step.
