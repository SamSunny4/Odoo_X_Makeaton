# Agent A | Codex

## Paste this into session A

> Own the shared foundation, authentication, common layout and integration checks. Read Enhanced_Problem_Statement.md, Implementation_Plan.md, plan/00_Shared_Contract.md and plan/04_Privacy_and_Security.md. Follow plan/01_Codex.md. First complete only the hour-2 baseline in the main checkout. Pause for the user to review and commit it. Resume in FirstGear-Codex on fg/codex, port 8001. From then on edit only the paths assigned to Codex. Do not merge or publish. Use fictional records only. At each checkpoint report paths, checks, results and blockers.

## 0–2 h | Make both other sessions independent

1. Prepare `.gitignore` before generating secrets. Exclude `.venv/`, local secrets, SQLite files and sidecars, uploads, logs, caches and local test outputs. Use the installed Python 3.13 and uv. In PowerShell, the intended dependency workflow is below.

```powershell
uv venv --python 3.13
Set-Content -LiteralPath requirements.in -Value 'Django>=5.2,<5.3' -Encoding ascii
uv pip compile requirements.in -o requirements.txt
uv pip sync requirements.txt
.\.venv\Scripts\python.exe -m django startproject config .
```

2. Create `core`, `office` and `timetable`. Keep default Django auth, sessions, messages, CSRF and template escaping. Use a locally generated ignored secret, loopback hosts only and a database inside this checkout. Set Asia/Kolkata, `USE_TZ=True`, SQLite `OPTIONS={"transaction_mode":"IMMEDIATE","timeout":5}`, and leave per-request transactions off.
3. Implement core models, roles, constants, filter, context, URL includes and migration from the contract. Configure login, POST logout and a basic `base.html`. Provide functional placeholder URL names, summary functions and seed hooks in both apps. Protect placeholder views. Neither app should require the other's implementation.
4. Add `seed_demo` with three linked roles, sample core rows and app hooks. Use locally supplied or randomly generated temporary passwords. No password resets on a second seed. Document the local setup without including credentials. Ensure default admin screens cannot bypass booking or payment validation.
5. Run `check`, `migrate`, `seed_demo` twice and `test core`. Verify sign-in and URL reversal. Give the developer the file list and exit main. If short on time, drop styling first.

**Gate** · B and C can run their own migration and test suites against this exact commit with the other app still a placeholder. After this gate only the owners edit the two feature folders. Do not rename core fields.

## 2–5 h | Shared visual language

- In `FirstGear-Codex` sync the pinned dependencies in a fresh environment. Use the classes in the shared contract. Create one clear header, role navigation, status text, error feedback, accessible focus states and mobile spacing.
- Give the office direct links to the day board and learner search. Show the instructor's upcoming lesson and link to the personal schedule. Show the learner's next lesson, unused vs reserved credits, balance and history.
- Read only the two summary functions. Handle missing links or empty records safely. Put the fictional-data notice on all pages. No global selectors that break feature forms.

## 5–9 h | Role checks and demo setup

- Verify account isolation, safe redirects, disabled users, missing roles, POST-only sign-out and anonymous restrictions. Use distinct profiles for role switching.
- Check the 10 instructors, 18 vehicles and relative dates. Add one simple setup guide for the other sessions and one developer-only local demo cleanup procedure in the run instructions. Keep destructive actions out of web routes.
- Test the shared layout at phone width and desktop width. Give B and C specific observations when problems are inside their templates.

## 9–12 h | Integration checks

- In `integration_tests/` use Django's client to cover enrolment → payment → booking, then report → confirm replacement → refresh both schedules. Run against a merged checkpoint. When a feature is still a placeholder, report the dependency and test the completed parts.
- Check admin-only collections, learner isolation, instructor assignments, and absence of raw IDs, uploads and card details. Test `seed_demo` twice on a fresh database.

## 12–16 h | Stabilise

Check the combined UI, fix only owned files, and document a clean local start including `uv venv --python 3.13`, `uv pip sync requirements.txt`, local credentials, migrate, seed and `runserver 127.0.0.1:8000`. Give the developer a two-minute walkthrough with the three profiles. Track unresolved issues by owner.

**Done when** · A fresh checkout starts with fictional records, every role reaches its correct home, shared pages work without network assets, and the merged test suite reports its actual results. After hour 16 accept only defect fixes. Stop edits at hour 18.
