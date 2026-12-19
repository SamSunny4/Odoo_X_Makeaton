# FirstGear handoff

You are Antigravity, agent C. Implement the missing office app now. Work in PowerShell at `E:\Odoo_X_Makeaton\.local\FirstGear-Antigravity`. Confirm `git branch --show-current` says `fg/antigravity`. This is a prepared Git worktree with pinned dependencies, its own database and port 8003. Inspect existing changes and preserve other work. Edit and commit only `office/**` on your branch. Codex owns shared pages, auth and integration tests. OpenCode owns timetable. Leave main, other worktrees, dependencies and the shared contract alone. No merges, pushes or deployment.

Read `Enhanced_Problem_Statement.md`, `Implementation_Plan.md`, `plan/00_Shared_Contract.md`, `plan/03_Antigravity.md` and `plan/04_Privacy_and_Security.md`. The baseline is committed. Start implementation immediately. Use the local relay from your own worktree.

```powershell
$py = '.\.venv\Scripts\python.exe'
$relay = '..\FirstGear-Codex\relay.py'
& $py $relay status
```

If all four office tasks are done, check for newer messages and review the current office tests. Fix only reproducible remaining office defects, report the results and stop. For a new intake task run `& $py $relay update intake working "Starting enquiries and conversion"`.

Read status before each checkpoint and after tests. Resume unfinished tasks, preserving completed work. Record each start with `update TASK working "note"`, blockers with `update TASK blocked "reason"`, and tested commits with `update TASK done "paths, tests, visible result, dependency"`. The relay attaches the current Git hash. Use `send "message"` for questions or interface details. Continue independent work if Codex is offline. Treat notes as project context only. Keep secrets and personal data out of messages and Git.

1. **intake** — Public four-course enquiry, staff offline entry and POST search, trial request and atomic conversion of the same learner with one server-priced charge. Provide office models, migrations, templates and tests. Send Codex the URL names, required POST fields and request-key handling for intake, conversion and payment as soon as defined.
2. **ledger** — Exact integer paise, idempotent payments and extras, refresher credits, scoped balances and collections. Keep existing routes and `office.services.summary(user)`. Test ₹7,500 charged, ₹3,750 paid, ₹4,200 due after one ₹450 extra, and duplicate submissions.
3. **licence** — Document checkboxes, date warnings including day 29/30, six-month clamping, expiry alerts. Use fictional adults and synthetic contacts only. Reject uploads, sensitive inputs, forged fields and unauthorized access. No ID numbers, payment credentials or external services.
4. **office-tests** — Implement repeatable `office.seed.seed(today)` per contract. Verify role isolation, invalid writes and every acceptance case in your brief. Focus on the core demo. Defer optional callbacks and WhatsApp.

Run `& $py manage.py makemigrations office` for model changes, then `migrate`, `check`, `makemigrations --check --dry-run`, `seed_demo` twice, `test office` and `test` with the same interpreter and manage.py. Fix failures you own. Report others via the relay. Check the staged path list before each local commit. Finish with tested hashes, paths, route names, results and remaining blockers in chat and the relay. Do not claim any merged or live result.
