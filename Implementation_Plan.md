# FirstGear | 20-hour implementation plan

**Target** · One developer supervising three coding sessions. One laptop, one school, one working demo. The clock includes review, integration and rehearsal. It does not assume 60 hours of human attention.

**Demo outcome** · Convert a trial enquiry, collect ₹3,750 against a ₹7,500 course, book a lesson, recover from a failed car, then show the updated learner schedule and instructor notes. Use a separate seeded learner for lesson 12. Keep the build usable without internet once dependencies are installed.

Read the [enhanced brief](Enhanced_Problem_Statement.md), [shared contract](plan/00_Shared_Contract.md) and [privacy decisions](plan/04_Privacy_and_Security.md). This is a plan. No application, account, database or retention job has been created.

## 1. Start these three sessions

| Session | Give it this brief | Owns after the shared starting point |
|---|---|---|
| A · Codex | [Foundation, user experience and integration tests](plan/01_Codex.md) | Project settings, authentication, shared components, role home pages, demo roster and end-to-end checks |
| B · OpenCode | [Timetable and breakdowns](plan/02_OpenCode.md) | All of `timetable/` including scheduling, credits, fleet availability, instructor notes and tests |
| C · Antigravity | [Enquiries, licence and money](plan/03_Antigravity.md) | All of `office/` including intake, enrolment, documents, licence dates, payments and tests |

**Your role** · Direct Codex, OpenCode and Antigravity. Codex prepares the shared foundation and integration checks. You own `main`, review business rules, merge each checkpoint and run the demo. OpenCode and Antigravity work in separate feature apps.

## 2. Recommended stack

| Choice | Why it fits |
|---|---|
| Python 3.13 and Django 5.2 LTS, current patched 5.2.x | Python 3.13, uv and Git are already on this PC. One framework provides sign-in, forms, migrations, HTML and tests. Resolve once, then pin the tested dependencies. [Django compatibility](https://docs.djangoproject.com/en/5.2/releases/5.2/) |
| SQLite, one local database per checkout | No database server to configure. Use short `atomic()` writes with SQLite `IMMEDIATE` transactions for schedule changes. Recheck availability inside the transaction. SQLite ignores `select_for_update()`. [Django database notes](https://docs.djangoproject.com/en/5.2/ref/databases/#transactions-behavior) |
| Django templates, local CSS, minimal vanilla JavaScript | Responsive daily table on desktop and compact cards on a phone. Ordinary links and POST forms work without a separate API. Refresh after changes. No CDN, websockets or build step. |
| Django test runner and browser checks | Use a repeatable dataset, a controllable clock in rule tests and three separate browser profiles. Keep dependencies small. |

This recommendation assumes the event allows a standalone Django app. The brief does not specify a required platform. If the event mandates an Odoo module, settle that before the first scaffold.

## 3. Twenty hours on one clock

| Elapsed | A · Codex | B · OpenCode | C · Antigravity | Your checkpoint |
|---|---|---|---|---|
| 0–2 h | Create the shared starting point on main | Read contract, draft boundary cases in chat | Read contract, draft form and ledger cases in chat | Check sign-in, migrations, app placeholders and test data. Commit the baseline and split worktrees. |
| 2–5 h | Navigation, role homes, local CSS | Book a lesson, show a filtered day, reject overlaps | Course page, intake, search, convert and charge once | Review one working path per session. Merge checkpoint 1. |
| 5–9 h | Responsive layouts, role tests, demo roster | Move, cancel, count credits, show personal schedules and leave | Licence warnings, payments, balances, learner summary | On main, enrol → pay → book → see the learner view. Verify another learner cannot see it. |
| 9–12 h | Cross-app tests and demo instructions | Report Car 7, replace it, handle no spare, save progress | Extras, refresher credits, seed data and optional callback list or owner grouping | Merge all. Show the Car 7 incident in three browser profiles. |
| 12–16 h | Integration fixes and permission checks | Race, time-boundary and recovery tests | Duplicate-submit, date and access tests | Review failures one at a time. Freeze features at hour 16. |
| 16–18 h | Fix only reported defects in owned files | Same | Same | Run clean database, permissions and conflict checks. Merge only tested fixes. |
| 18–20 h | Stop edits | Stop edits | Stop edits | Rehearse twice, verify offline start, prepare backup screenshots of fictional data and reset the demo. |

**Budget** · 2 + 3 + 4 + 3 + 4 + 2 + 2 = **20 hours**. Hours 16–20 stay reserved. Agent speed is uncertain, so the checkpoints determine what gets cut.

**WhatsApp bot** · A small real WhatsApp bot can fit as a stretch feature if the Meta WhatsApp Business Platform setup is already ready. C can spend up to 2 hours during hours 9–12 on an inbound FAQ menu, lead capture and staff handoff. Drop callback tracking and owner grouping first. If the verified business number, access token and public HTTPS webhook are not ready, use a WhatsApp click-to-chat link or a local webhook simulator for the demo, then defer the live bot. See [WhatsApp integration notes](plan/05_WhatsApp.md).

## 4. Keep the agents isolated

The workspace already has a Git repository on `main`. Use [Git worktrees](https://git-scm.com/docs/git-worktree) so each editor sees a separate checkout. Commands below are for implementation time.

1. Ask Codex to complete only the baseline in the main checkout. OpenCode and Antigravity can review in parallel without editing it. Commit the documents and reviewed scaffold, including placeholder apps, initial migration, dependency lock and ignore rules. Confirm `git status --short` is empty.
2. From the repository root run the following once. Use unused sibling directories. Reopen Codex in its new directory before resuming coding.

```powershell
git worktree add -b fg/codex ..\FirstGear-Codex main
git worktree add -b fg/opencode ..\FirstGear-OpenCode main
git worktree add -b fg/antigravity ..\FirstGear-Antigravity main
git worktree list
```

3. Open each tool in its matching directory. Each uses its own ignored `.venv`, local settings, database and server port. Main uses 8000, Codex 8001, OpenCode 8002 and Antigravity 8003. Use the same committed lockfile. Never copy live databases. Browser cookies are shared across localhost ports, so use separate profiles or per-checkout cookie names.
4. At each checkpoint, ask for the commit hash, changed paths, tests and open issues. Review each path list since the previous merge with `git diff --name-only main...fg/opencode` or its equivalent. Reject out-of-scope edits. Only you merge into main.

```powershell
git merge --no-edit fg/codex
git merge --no-edit fg/opencode
git merge --no-edit fg/antigravity
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py test
```

Stop on a failed command. Return defects to the owner. After a green checkpoint, each session with a clean worktree runs `git merge --ff-only main` before resuming. If the branch advanced, pause and review the divergence before merging. No force pushes, history rewrites or remote deployments are needed.

## 5. Prove the app works

| Test on main | Pass condition |
|---|---|
| Trial → Car Learner → half payment | One record, ₹7,500 charged once, ₹3,750 outstanding and 20 included lessons. |
| Two tabs claim the same car or instructor | One save succeeds. The other reports a conflict or retry. A 07:45 start after 07:00–07:45 succeeds. |
| Car 7 fails | Only eligible alternatives appear. After confirmation and refresh, both users see the same replacement. With no spare, the warning persists and no lesson is consumed. |
| Cancel a 10:00 lesson at 07:00 and 07:01 on separate records | First credit released, second used once. Repeat submission changes nothing. |
| Complete the twelfth lesson and switch instructors | Eight unused credits and a visible skill note for the next assigned instructor. |
| Licence issued 29 vs 30 days ago | Early warning only on day 29. Six-month calculation handles short months. |
| Change a learner ID, submit a forged payment, upload a file | Access denied or request rejected. No record changes or file writes. |
| Restore a fresh demo | The three roles can sign in, all pages work offline and no real personal information is present. |

## 6. If progress slips

- **Hour 5** · Keep a table and ordinary links. Cut design embellishments and any custom JavaScript.
- **Hour 9** · Keep balances per learner. Cut owner grouping and secondary filters first.
- **Hour 12** · If ranking is unreliable, list eligible vehicles for manual selection. Preserve the checks on confirmation and the unresolved state.
- **Hour 16** · Freeze. Never trade away access checks, credit correctness or prevention of double bookings. Document any missing feature.
- **Later** · Self-booking, file uploads, statutory registers, GST invoicing, notifications, payroll, AI calls, chatbots and predictive maintenance stay outside this demo.
