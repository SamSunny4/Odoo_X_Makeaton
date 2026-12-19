# FirstGear workflow audit

This review covers the Django school app, its attached chat widget and the handoff from the separate voice receptionist. It uses the current working tree, including the new account and recovery flows. The scenarios below ran against fresh in-memory SQLite databases with fictional people, Django's test client and the scheduling services. Weather requests were disabled. Some cases advanced the clock passed to a service. No live learner records or external services were used.

**Reproduced** means I observed the result in an isolated scenario. **Code review** means the implementation shows the behavior, but I did not exercise the entire user journey. **Decision** identifies a rule the school should specify before changing the behavior. The suggested checks describe what should pass after a fix.

## Resolution status (20 December 2026)

All items below have been addressed and covered by automated tests (**168/168** passing in `manage.py test`), with item #6 intentionally kept connected per owner request.

| # | Status | Resolution |
| --- | --- | --- |
| 1 | Fixed | `Payment.status` separates `confirmed`, `demo`, and `reversed`; `learner_pay` logs `demo` only; migration `office.0008` reclassifies legacy `lpy-` / self-recorded learner payments; admin **Reverse payment** and **Void charge** added. |
| 2 | Fixed | `close_course_records()` releases future lessons on withdrawal, routes in-progress classes to office review, clears waitlists/share links, closes callbacks, and blocks post-withdrawal completion and mutations. |
| 3 | Fixed | Office moves create proposals (`proposed_*`) leaving `LicenceRecord.test_date` untouched until accepted; cancellations/expiries clear stale pending test dates when no other test booking remains. |
| 4 | Fixed | Optional office moves (Timetable and **Slots**) keep the original confirmed booking intact until acceptance; declining or expiring (including once the original lesson starts) reverts only the proposal. |
| 5 | Fixed | `disable()` withdraws pending leave requests and flags started/in-progress classes for the audited office **Lesson outcomes awaiting review** queue (`taught`, `absent`, `interrupted`, `released`). |
| 6 | Kept by request | Website chatbot remains connected on the landing page per owner instruction (`"i want chatbot in website"`), with per-day fingerprint deduplication, `web_enquiry` session linking, and `Evening` shift support added. |
| 7 | Fixed | `_validate_slot()` enforces `pickup_minutes` across learners as well as instructors and vehicles, plus pending proposal windows. |
| 8 | Fixed | `require_login=True` enforced across `instructor_choices()`, `available()`, `slots`, `fill_vacancy()`, recovery, and admin web `book`/`move`/`resolve`. |
| 9 | Fixed | Added overdue outcome queue (`end <= now - 2h` or flagged), `Lesson.Status.NO_SHOW`, and instructor **Send to office review**. |
| 10 | Fixed | `fill_vacancy()` runs after committed moves (direct and accepted proposals) as well as cancellations, excluding `needs_reschedule` conflicts and 0-credit learners. |
| 11 | Fixed | `emergency()` records an `InstructorBlock` checked in all slot searches and recovery, with a **Return to duty** action (`timetable:close_block`). |
| 12 | Fixed | Completed courses block practice bookings until reopened; adding an extra/refresher credit explicitly reopens a `completed` course. |
| 13 | Fixed | `_assert_version()` runs inside `transaction.atomic()` under `select_for_update()` across `move`, `cancel`, `release`, `resolve`, `resolve_outcome`, `flag_review`, and `revoke_weather`, rejecting missing or stale tokens. |
| 14 | Fixed | Added `ContactAttempt` logging distinguishing `Uncontacted`, `No answer (N)`, and `Reached (X of Y)`; live alerts keep flagging urgent offers until actually reached. |
| 15 | Fixed | `Lesson.instructor_rate_paise` snapshots the instructor rate at completion; migration `timetable.0013` backfills existing completed rows (`db.sqlite3` profiles at `0` lock at `0` until rates are configured). |
| 16 | Fixed | Added `request_key` deduplication on `Fuel` and `Fine` (plus cross-log odometer validation and `avg_kmpl` recalculation). |
| 17 | Fixed | `match_fines_for_lesson()` runs on lesson completion; `/academy/operations/` adds **Retry match** and **Reset to unconfirmed**. |
| 18 | Fixed | Closure revokes `FamilyAccess` and clears `WaitEntry`; withdrawal blocks `licence_guide`, password reset, uploads, share creation, and fee additions. |
| 19 | Fixed | Persisted `onboarding_error`/`last_error`, `last_attempt_at`, and `delivered_at` tracking; added **Needs setup** filter, inline **Invite / retry**, and **Confirm invite delivered**. |
| 20 | Fixed | Performance report and CSV export combine fuel, service, and fine totals per vehicle and exclude withdrawn learners from active conversion. |

## Original audit findings

## Fix first

### 1. Simulated payments count as collections · Reproduced

A learner with ₹7,500 outstanding used the demo UPI checkout for ₹7,500. The statement then showed zero due and the course report counted ₹7,500 collected. The checkout discloses the simulation, but the payment record and office reports have no equivalent distinction.

Keep simulations in a separate dataset or require an explicit settlement status. Verify that an unconfirmed checkout changes neither the balance nor cash, UPI, card, revenue and export totals. Provide an audited correction path for mistaken entries.

[Checkout](../office/views.py#L841) · [Ledger](../office/services.py#L126) · [Report](../academy/operations.py#L163)

### 2. Withdrawal leaves chargeable lessons behind · Reproduced

I withdrew a learner with a future practice lesson. The recovery pass left it booked with one reserved credit. Recording the outcome after the scheduled end converted that credit to used. The office gets a warning, but the instructor can still treat the booking as current.

Preserve history. Require a decision on future lessons, offers and waitlist entries before finalizing withdrawal. Release school-cancelled reservations for free and route lessons already underway for review. Check that no new chargeable outcome can be recorded for a lesson scheduled after withdrawal.

[Closure](../office/views.py#L634) · [Outcome](../timetable/services.py#L505)

### 3. Declining a proposed change leaves the wrong RTO date · Reproduced

I moved a school test booking from 23 to 24 December. The licence record changed immediately, while the learner's reply was pending. After a decline it still showed 24 December. Learner booking options then use the recorded date as a restriction. This affects office moves. Automatic recovery already searches the original test time only.

Track the official appointment separately from the vehicle and instructor reservation. Changing the latter must never silently change the former. Check decline, expiry, resource changes and explicit appointment corrections.

[Move](../timetable/services.py#L342) · [Cancellation](../timetable/services.py#L430) · [Learner date selection](../academy/booking.py#L162)

### 4. An office proposal removes the original booking immediately · Reproduced

A 09:00 practice booking moved to 10:00 before the learner accepted. On timeout the booking was cancelled and the credit released. The learner lost the original time despite no actual disruption.

Distinguish a proposed move from mandatory recovery. For an optional move keep the confirmed slot until acceptance, reserve only one credit, and release the proposed slot on decline or timeout. For a breakdown, do not restore an unusable slot.

[Move](../timetable/services.py#L306) · [Expiry](../timetable/recovery.py#L183)

### 5. Instructor offboarding can strand lesson outcomes · Reproduced

I deactivated a coach five minutes into class. Login was disabled and the lesson stayed booked through a maintenance pass the following day. Only the assigned instructor can record completion. The future-lesson search deliberately skips classes already underway.

Show open outcomes before deactivation. Revoke access immediately and send unfinished classes to a named office queue with audited choices for taught, interrupted, absent or released. Verify each outcome against credits and payroll.

[Deactivation](../core/access.py#L50) · [Recovery](../timetable/recovery.py#L187) · [Completion](../timetable/services.py#L505)

### 6. The chatbot is still connected to the website · Code review

The landing page loads the widget and supplies the Django chat endpoint. The endpoint can create learner enquiries and callbacks. This conflicts with the requested separation. The voice receptionist has a separate manual import workflow.

Remove the public widget, assets and route together. Keep the standalone sandbox usable and check the landing page makes no chatbot requests.

[Landing page](../office/templates/office/landing.html#L182) · [Chat handler](../office/views.py#L469) · [Voice import](../academy/intake.py#L49)

## Scheduling, credits and recovery

| # | Evidence | What happens | Recommended check |
|---|---|---|---|
| 7 | Reproduced | A learner's first lesson ended at 15:45. A manual booking with different staff and car accepted a 15:45 second lesson with pickup at 15:25. The slot finder correctly omitted it. | Apply the same pickup intervals to learners, instructors and vehicles in [final validation](../timetable/services.py#L235) and [slot search](../academy/booking.py#L72). |
| 8 | Reproduced | Automatic recovery assigned two lessons to a qualified instructor with no linked user. That coach cannot log in to see or complete them. | Require usable portal access for independent assignments or show a staffed manual fallback. Check [eligibility](../timetable/services.py#L160) for pending invitations and disabled accounts. |
| 9 | Reproduced | An accepted class without a recorded outcome stayed booked with its credit reserved two days after it ended. | Add an overdue outcome queue and reminder. Keep the credit disputed until staff distinguish a missed lesson from missing paperwork. [Maintenance](../timetable/recovery.py#L183) |
| 10 | Reproduced | A learner moved off a 12:00 slot. The eligible waitlist entry remained, with no offer for the vacated time. | Trigger [vacancy matching](../timetable/recovery.py#L133) after committed moves as well as cancellations. Verify only one offer for a released time. |
| 11 | Reproduced | Emergency cover moved a lesson from I1 to I2. Another learner could immediately book I1 for that very hour. | Record an unavailable interval with an end time, allow a return-to-duty action and use it in all searches. [Emergency action](../timetable/views.py#L349) · [One-search exclusion](../timetable/recovery.py#L50) |
| 12 | Reproduced · Decision | I closed a course as completed with credits remaining and could still book another practice lesson. Photo retention treats the course as ended, while scheduling still treats it as enrolled. | Decide how leftover credits and paid add-ons work. Require an explicit extension or new enrolment before resuming a closed course. [Course end](../academy/portraits.py#L46) · [Booking](../timetable/services.py#L201) |
| 13 | Code review | Moving the same lesson twice can leave the office reading two different versions. Learner replies check a version, while ordinary office moves and cancellations submit the lesson ID without that check. | Open the same booking in two office tabs. Save the first change and make the second require a refresh before overwriting it. [Office forms](../timetable/templates/timetable/day.html#L71) |
| 14 | Code review | Imminent changes rely on learners opening the portal. The alert endpoint polls signed-in pages, with no record of delivery. A close-to-start offer can expire before the learner sees it. | Put urgent changes in a staff call queue, record contact attempts and show uncontacted learners separately. [Alerts](../academy/alerts.py#L16) · [Offer deadline](../timetable/recovery.py#L23) |

## Reporting, records and access

| # | Evidence | What happens | Recommended check |
|---|---|---|---|
| 15 | Reproduced | Changing today's hourly rate from ₹100 to ₹200 changed pay for the same historical 45-minute lesson from ₹75 to ₹150. | Store effective-dated rates or a rate snapshot per lesson. A new rate must leave earlier [payroll exports](../academy/operations.py#L166) unchanged. |
| 16 | Reproduced | Submitting the same ₹1,000 fuel entry twice created two rows and ₹2,000 of reported cost. The fine form also creates a fresh row on each submission. | Give each [expense submission](../academy/operations.py#L108) a unique request key. Preserve legitimate purchases with identical amounts. |
| 17 | Reproduced | I logged a fine before the instructor completed the matching lesson. Saving the outcome later left the fine unmatched. The screen only allows driver confirmation on a matched lesson. | Retry matches after completion and add an office review action. Never infer the driver from the time alone. [Fine matching](../academy/operations.py#L129) |
| 18 | Reproduced · Decision | After withdrawal, a family link remained unexpired and the learner could still open the full licence guide. The photo was treated separately. | Specify post-course access for learners and family members. Show active shares at closure and let staff and learners revoke them. [Guide](../academy/mock.py#L74) · [Family view](../academy/learning.py#L144) |
| 19 | Code review | Account setup requires the office to hand over the invitation. When OTP is unavailable, the profile can be saved without creating a login. The new account may still be considered for teaching. | Show an onboarding queue with missing phone, verification unavailable, invite issued, expired, activated and disabled states. Verify the office can reissue after setup is restored. [Invitation](../core/access.py#L64) |
| 20 | Code review | The course report totals fuel and counts outages, but does not include service costs in per-vehicle running costs. | Show fuel, service and other recorded expenses separately, with a combined operating cost and a clear reporting period. [Report](../academy/operations.py#L175) |

## Scope and verification limits

These findings describe observed behavior or specific code paths. They do not establish that any real learner was charged or that any live record was affected. I did not test a live payment gateway, Firebase SMS delivery, external RTO systems, Colab performance, production capacity, or browser layout. The existing suite passed in the preceding implementation step. The isolated audit scenarios above exercise additional cases. No application fixes are included in this report.
