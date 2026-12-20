# Reading the revenue panel

[Open local dashboard](http://127.0.0.1:8000/revenue/) · [Setup and accounts](../README.md) · [Operations](operations.md) · [Architecture](../ARCHITECTURE.md)

Sign in as office staff. Both **Overview & charts** (`/revenue/`) and **Collections & dues** (`/office/collections/`) sit under the single **Revenue** navigation tab — analytics and charts on `/revenue/`, operational unpaid follow-up and overdue installments on `/office/collections/`. Choose **Today**, **7 days**, **30 days**, **90 days** or **All time**. The default is the most recent 30 days including today in Pune. Future entries are excluded.

## What the figures mean

| Figure | Calculation |
| --- | --- |
| Collected | Sum of **confirmed** payments by payment date, including receipts for government fees. Simulated `demo` checkouts and `reversed` payments are excluded. |
| Billed | Sum of non-voided charges by charge date, including course fees, extras and licence fees |
| Change | Selected total minus the preceding period of the same length. Today compares with yesterday. All time has no comparison. |
| Average payment | Total confirmed collections divided by confirmed payment count, rounded to the nearest paise |
| Outstanding today | Non-voided charges to date less confirmed payments to date across **active** (non-withdrawn) enrolled learners. Withdrawn balances appear separately on Collections. This amount stays fixed when the period changes. |
| Fuel logged / Fines | Actual fuel purchases and traffic fines logged in `/academy/operations/` during the selected window |
| Estimated net cash | Collections less recorded maintenance and the current daily rate of active vehicles multiplied by the selected day count |
| After maintenance | All-time receipts less maintenance. No historical operating rates are available. |

A learner can pay this week for a course billed last month. Collections can therefore exceed billing within a particular period. Use **Outstanding balances** to follow up, starting with the largest amounts. Choose a learner to open their ledger.

## Chart controls

- **Running total** starts from zero at the beginning of the selected range. The last point matches the headline totals.
- **Daily** compares individual dates. Long histories group consecutive days into at most 90 intervals. The last interval may be shorter. A single date uses bars only.
- Hover, tap or move the slider with the arrow keys to read exact values. Open **View daily figures** or its interval equivalent for the underlying table.
- The payment ring shows the share of money received by method. Counts beside the methods show transactions. Course bars compare collections with charges using a shared scale. Charge type bars show the share of all charges.
- **Export CSV** downloads the period rows with inclusive start and end dates and exact INR amounts. It contains no learner names. The separate [performance report](http://127.0.0.1:8000/academy/reports/) exports course totals, payroll estimates and fleet activity in paise.

## Reconcile the dashboard

On a fresh demo database, four course charges of ₹7,500 total ₹30,000. One UPI payment of ₹3,750 leaves ₹26,250 outstanding. Record a partial payment from a different learner, then compare the changed total, payment ring and CSV. Select **90 days** to include the seeded maintenance entry from 60 days ago.

The cash figure is an operating estimate. Fuel purchases and fines appear alongside maintenance on `/revenue/`, and the [performance report](http://127.0.0.1:8000/academy/reports/) combines fuel, service, and fine totals per vehicle alongside active conversion (excluding withdrawn learners) and payroll. Each completed lesson snapshots `instructor_rate_paise` at completion so later rate edits never rewrite historical pay (migration `timetable.0013` backfills older completed lessons from `InstructorProfile.hourly_paise`; seeded profiles with rate `0` remain `0` until configured).

## Installments and optional GST breakup

- **Installment milestones** (`Installment`) track expected payment due dates and lesson-gate triggers (default 50/50 split before Lesson 10 for Car courses / Lesson 5 for Two-Wheeler, or 100% due on enrolment for Refresher). Only **confirmed** payments allocate FIFO across milestones; simulated `demo` checkouts and `reversed` payments never mark a milestone paid. Overdue counts and amounts appear on **Collections**, admin **Home → Payments**, and the live admin banner.
- **Optional GST breakup:** The app does not move money or alter recorded invoice totals and balances. On printable learner bills (`/academy/statement/<pk>/?gst=1&rate=18|12|5`), an optional informational breakup splits taxable driving school services (`base + CGST + SGST`) using exact integer paise rounding and keeps government RTO fees separate as exempt.
