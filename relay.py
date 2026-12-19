"""FirstGear's local, shared progress log. Run from a Git worktree."""
import argparse
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path


TASKS = {
    "home": "codex",
    "recovery": "codex",
    "integration": "codex",
    "intake": "antigravity",
    "ledger": "antigravity",
    "licence": "antigravity",
    "office-tests": "antigravity",
    "callbacks": "antigravity",
    "callback-check": "codex",
}
STATES = ("working", "blocked", "done")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, utc TEXT DEFAULT CURRENT_TIMESTAMP,
            author TEXT NOT NULL, revision TEXT NOT NULL,
            task TEXT, state TEXT, note TEXT NOT NULL
        )
    """)
    return db


def post(db, branch, revision, note, task=None, state=None):
    author = branch.removeprefix("fg/")
    if branch not in ("fg/codex", "fg/antigravity"):
        raise ValueError("Post from fg/codex or fg/antigravity.")
    if task and TASKS.get(task) != author:
        raise ValueError(f"{author} does not own {task}.")
    note = note.strip()
    if not note or not note.isprintable() or len(note) > 1000:
        raise ValueError("Use one line of 1-1000 printable characters.")
    with db:
        return db.execute(
            "INSERT INTO events(author, revision, task, state, note) VALUES(?,?,?,?,?)",
            (author, revision, task, state, note),
        ).lastrowid


def wait_for_event(db, after, seconds):
    """Return on the first new event, without holding a read lock while idle."""
    deadline = time.monotonic() + seconds
    while not db.execute("SELECT 1 FROM events WHERE id > ? LIMIT 1", (after,)).fetchone():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(1, remaining))
    return True


def board(db, after):
    states = {}
    events = []
    for seq, utc, author, rev, task, state, note in db.execute("SELECT * FROM events ORDER BY id"):
        if task:
            states[task] = state
        if seq > after:
            label = f"{task} {state}" if task else "message"
            events.append(f"#{seq} {utc}Z {author}@{rev} [{label}] {note}")
    for key, owner in TASKS.items():
        print(f"{owner:12} {key:14} {states.get(key, 'ready')}")
    for line in events:
        print(line)


def main():
    # A PowerShell pipeline can have a legacy encoding that cannot display ₹.
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status", help="Show task states and messages from both sessions")
    status.add_argument("--after", type=int, default=0, help="Show events newer than this ID")
    status.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                        help="Wait up to this long for an event newer than --after")
    send = commands.add_parser("send", help="Leave a message for the other session")
    send.add_argument("note")
    update = commands.add_parser("update", help="Record progress on a task you own")
    update.add_argument("task", choices=TASKS)
    update.add_argument("state", choices=STATES)
    update.add_argument("note")
    args = parser.parse_args()

    # All linked worktrees resolve to the same Git directory, even from subfolders.
    root = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).parent
    with closing(connect(root / ".local" / "relay.sqlite3")) as db:
        if args.command == "status":
            if args.wait and not wait_for_event(db, args.after, args.wait):
                print(f"No new events after #{args.after}.")
            board(db, args.after)
            return
        try:
            seq = post(db, git("branch", "--show-current"), git("rev-parse", "--short", "HEAD"),
                       args.note, getattr(args, "task", None), getattr(args, "state", None))
        except ValueError as exc:
            parser.error(str(exc))
        print(f"Recorded #{seq}")


if __name__ == "__main__":
    main()
