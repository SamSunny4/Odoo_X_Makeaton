# Reading the revenue panel

[Open local dashboard](http://127.0.0.1:8000/revenue/) · [Setup and accounts](../README.md) · [Operations](operations.md) · [Architecture](../ARCHITECTURE.md)

Sign in as office staff. Choose **Today**, **7 days**, **30 days**, **90 days** or **All time**. The default is the most recent 30 days including today in Pune. Future entries are excluded.

## What the figures mean

| Figure | Calculation |
| --- | --- |
| Collected | Sum of payments by payment date, including receipts for government fees |
| Billed | Sum of charges by charge date, including course fees, extras and licence fees |
| Change | Selected total minus the preceding period of the same length. Today compares with yesterday. All time has no comparison. |
| Average payment | Total collected divided by payment count, rounded to the nearest paise |
| Outstanding today | All charges to date less payments to date across enrolled learners. This amount stays fixed when the period changes. |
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

The cash figure is an operating estimate. Actual fuel purchases and payroll appear separately in performance reports. Payroll uses completed teaching minutes at the instructor's current hourly rate. Internal test reservations are excluded from teaching hours. The app does not calculate GST or move money.
