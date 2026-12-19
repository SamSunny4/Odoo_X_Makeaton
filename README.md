# FirstGear

Local driving school demo for Pune. Use fictional data only. The shared baseline includes sign-in, role navigation, the course list and the demo roster. Office and timetable workflows are placeholders at this checkpoint.

## Start a checkout

Use PowerShell from the checkout root with Python 3.13 and uv installed. Install from the committed pins in each new checkout. Once installed, Django runs offline.

```powershell
uv venv --python 3.13
uv pip sync requirements.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open [the course list](http://127.0.0.1:8000/) or [sign in](http://127.0.0.1:8000/login/). Change the port in the command and URL for each worktree.

| Checkout | Port | Feature directory |
| --- | --- | --- |
| Main | 8000 | Developer review |
| FirstGear-Codex | 8001 | Shared project and core |
| FirstGear-OpenCode | 8002 | `timetable/` |
| FirstGear-Antigravity | 8003 | `office/` |

Each checkout generates its own secret key, SQLite database and random demo passwords. Open the corresponding local text file privately to sign in. Use separate browser profiles to see all roles at once. Keep these files out of Git, screenshots and chat.

| Account | Access | Password file |
| --- | --- | --- |
| `office_demo` | School office | `.local/office_demo.txt` |
| `coach_demo` | Instructor I01 | `.local/coach_demo.txt` |
| `learner_demo` | Demo Learner | `.local/learner_demo.txt` |

Run `seed_demo` again after updating a feature app. It calls `office.seed.seed(today)` followed by `timetable.seed.seed(today)` and preserves existing passwords. For a lost password, run `.\.venv\Scripts\python.exe manage.py changepassword learner_demo` with the relevant account name. A manual change leaves the original text file stale.

## Verify changes

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test core
.\.venv\Scripts\python.exe manage.py test
```

Follow the [shared contract](plan/00_Shared_Contract.md). Generate migrations only for the app you own, using `manage.py makemigrations timetable` or `manage.py makemigrations office` before the checks above. Run `migrate` after pulling new migrations. Keep each checkout's database and credentials local.

## Remove a disposable demo

Stop the server with Ctrl+C. Verify the checkout and confirm its data can be discarded. Delete only the disposable `db.sqlite3` and its sidecars, the three demo password files and `.local/secret-key`. Check for any demo logs and screenshots separately. Repeat for each checkout after judging as described in the [privacy plan](plan/04_Privacy_and_Security.md). Recreate the demo with `migrate` and `seed_demo`. There is no automatic cleanup or public reset route.
