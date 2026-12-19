# Historical worktree and relay notes

These notes cover the original parallel build. For the combined application use [the current setup](../README.md#start-a-checkout). The following port assignments refer to the original checkouts.

| Checkout | Port | Feature directory |
| --- | --- | --- |
| Main | 8000 | Developer review |
| FirstGear-Codex | 8001 | Shared project and core |
| FirstGear-OpenCode | 8002 | `timetable/` |
| FirstGear-Antigravity | 8003 | `office/` |

## Historical branch reviews

These snapshots predate the current registration flow. Use main on port 8000 for student login testing.

This workspace has linked worktrees in the main checkout's ignored `.local/FirstGear-Codex` and `.local/FirstGear-Antigravity`. From the Codex worktree use the following commands.

```powershell
.\.venv\Scripts\python.exe relay.py status
.\.venv\Scripts\python.exe -m integration_tests.review
```

The review command exports the committed Codex project and Antigravity's committed `office/` to a new ignored folder named for both revisions. It runs checks, migrations, two seeds and the full suite, then prints a local start command. Open the review folder's own `.local/` for its temporary passwords. Reuse the same folder for the same revisions. The helper never overwrites an existing folder. This snapshot is for review only. Keep editing the feature worktrees.

## Coordinate sessions

Use [the Antigravity handoff](../ANTIGRAVITY.md) for the office worktree. Run the same relay script from each session's own current directory. From Antigravity, use `..\FirstGear-Codex\relay.py` in place of `relay.py`.

```powershell
.\.venv\Scripts\python.exe relay.py status --after 3
.\.venv\Scripts\python.exe relay.py status --after 3 --wait 60
.\.venv\Scripts\python.exe relay.py send "Please verify the latest checkpoint."
```

Use the last event number you saw for `--after`. With `--wait 60`, status returns when a newer message or task update arrives, or after one minute. Each call waits once.

Run `update TASK working|blocked|done "note"` with one state from the owning branch. Include paths, test results, visible changes and blockers. Messages and task updates share one local SQLite log in the main checkout at `.local/relay.sqlite3`. Git supplies the current branch and commit. This is a cooperative log for trusted local sessions. Check it at each checkpoint. It cannot wake a stopped agent, run commands or merge branches. Never post credentials or learner data.
