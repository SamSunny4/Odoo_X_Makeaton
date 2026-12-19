# Agent C | Antigravity

## Paste this into session C

> Own FirstGear's public course page, enquiries, enrolment, document checklist, licence dates and payments. Read Enhanced_Problem_Statement.md, Implementation_Plan.md, plan/00_Shared_Contract.md and plan/04_Privacy_and_Security.md. Follow plan/03_Antigravity.md. Before the baseline, draft form and ledger tests in chat only. Then work exclusively in FirstGear-Antigravity, branch fg/antigravity, port 8003. Edit only office/**. Do not edit core files, timetable code, settings, dependencies or main. Deliver templates, services, migrations, tests and seed hook. Report checkpoint commits and test results. Use fictional records only. Do not add government ID fields or uploads.

## 0–2 h | Prepare sample cases

Draft the expected ₹7,500 half-payment example, an unconverted trial, a ₹450 extra, a second ₹700 refresher, duplicate submissions, day 29 vs 30 and a month-end licence issue. After the baseline, follow A's local setup in this worktree.

## 2–5 h | Public page to enrolment

- Render all four courses from `core.courses.COURSES`. Include durations, practical counts and other inclusions. Explain the fictional demo and offer example inputs.
- Public form accepts a fictional name, synthetic phone, course and preferred time only. Force `source=web` and `stage=enquiry` on the server. Never return an existing learner record to an anonymous visitor. Reject unexpected uploads.
- Admin can add offline leads, search by name or phone, enter a fictional pickup location, record instructor preference and learner's licence status, and mark a trial request. Keep personal search terms out of query strings and access logs. A trial doesn't consume credits.
- Convert the same core learner row once. In one atomic transaction reload its stage, set enrolled and create exactly one initial course charge using server-side pricing. Add a uniqueness constraint for the initial charge. Preserve prior contact details. Don't create another User automatically. A's linked demo learner is used for the personal login.
- Keep app-specific data in `office`. Suggested models are `LicenceRecord` with a OneToOne learner, `Charge` and `Payment` with learner references, integer paise, local date and unique request keys. Only C's services update learner intake fields and `added_credits`.

**Gate** · Demonstrate a new web enquiry, staff search, trial request, enrolment and one initial bill even after a repeated POST.

## 5–9 h | Licence status and payment ledger

- Store only `id_seen`, `address_proof_seen`, `photo_seen`, `checked_by`, `checked_at`, optional learner's licence issue date, test date and result. Use fictional examples. No number, image, URL, signature or binary field. An unchecked box means pending.
- Calculate eligibility with 30 days and expiry with six calendar months, clamping to the last valid day. Warn on early test, test after expiry, expiry in 0–14 days or already expired. If issue date is missing, show pending. Treat these as brief-based reminders. Do not imply RTO approval.
- Accept positive payments with mode `cash`, `card` or `upi`, date and amount. Convert decimal input to integer paise exactly, reject excess precision and overpayment for this demo. No gateway credentials or payment identifiers. Use one server-generated request key per form to prevent duplicate entries.
- Compute charge and payment sums independently so multiple rows cannot multiply totals. Show charged, collected and outstanding. Implement `office.services.summary(user)` as contracted. Only admin sees all records. A learner can read their own detail, with no admin controls or other people's balances.

## 9–12 h | Extras, collections and demo data

- Charge ₹450 for a demo extra or ₹700 for another refresher. Save the charge and increment `added_credits` once in a single transaction. The first refresher already grants one included lesson. Prevent duplicate additions on refresh.
- Build `office:collections` with admin-only unpaid balances and sums of payments grouped by course. Label collections accurately. Course enrolment alone never counts as money received.
- Seed one initial charge per seeded enrolled learner, ₹3,750 received for Demo Learner and a licence nearing expiry. Seed a separate sample trial enquiry. Use stable keys. Running seeds twice must produce the same totals.

### Optional manual callbacks · 30 minutes maximum

From the [updated notes](../enhanced_probstatement.txt), give staff a due-today list for enquiry and licence renewal calls. Use an office-only `Callback` with learner, reason, due date and outcome (pending, reached, retry, declined). Staff set the renewal follow-up date manually. A learner's licence expiry is not a driving licence renewal date. Stop reminders after a decline. Use invented contacts, with no actual dialling, call recording or messaging. Trade the owner grouping for this if necessary. Defer callbacks if the core flow still fails.

### Optional WhatsApp bot · Up to 2 hours, only if credentials are ready

Follow [plan/05_WhatsApp.md](05_WhatsApp.md). Implement only an inbound course FAQ menu, enquiry capture and a clear handoff to office staff. First confirm the user has a WhatsApp Business account, configured test or business number, Meta app credentials and a reachable HTTPS callback URL. Never put tokens in source control. Validate webhook signatures, ignore duplicate delivery IDs, store the minimum contact and conversation details, and provide a human contact route. Use fixed, reviewed answers instead of a locally hosted LLM. If setup is missing, deliver the click-to-chat link and simulator only. This stretch feature replaces manual callbacks and owner grouping. Defer it if core tests are not green.

## 12–16 h | Check the boundary cases

| Scenario | Expected outcome |
|---|---|
| Enrol twice, submit the same payment twice | One initial charge, one payment |
| ₹7,500 charge, ₹3,750 paid, add ₹450 | ₹4,200 due, one more lesson entitlement |
| Two ₹700 refresher lessons | ₹1,400 charged, two credits before any booking |
| 31 August 2026 issue | 28 February 2027 demo expiry |
| Trial only, missing issue date | No charge, no credits, no invented dates |
| Optional callback due today, then declined | Appears for admin only and leaves the active list after decline |
| Learner or instructor POSTs a payment, or visits a different learner | Denied, no disclosure and no mutation |
| Public requester submits role, credit count, ID number or file | Reject unexpected sensitive data and persist no privileged changes |

Run `manage.py makemigrations office`, `manage.py migrate` and `manage.py test office` with this checkout's Python. Report the URLs, migration and test results.

**Cut first** · Owner grouping and decorative landing-page work. Preserve conversion, individual balances, date warnings and access checks. After hour 16 fix only reported defects. Stop edits at hour 18.
