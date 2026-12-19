"""Build an isolated demo from the two local commits without merging branches."""
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    shared = git("rev-parse", "--verify", "refs/heads/fg/codex").decode().strip()
    office = git("rev-parse", "--verify", "refs/heads/fg/antigravity").decode().strip()
    root = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()).parent
    destination = root / ".local" / f"Review-{shared[:8]}-{office[:8]}"
    if destination.exists():
        raise SystemExit(f"Review already exists at {destination}. Existing files left intact.")
    destination.mkdir(parents=True)
    print(f"Review folder: {destination}", flush=True)
    for commit, paths in (
        (shared, ["manage.py", "config", "core", "templates", "static", "timetable",
                  "integration_tests", "relay.py", "requirements.txt"]),
        (office, ["office"]),
    ):
        archive = git("archive", "--format=zip", commit, "--", *paths)
        with ZipFile(BytesIO(archive)) as files:
            files.extractall(destination)

    for command in (["check"], ["makemigrations", "--check", "--dry-run"],
                    ["migrate", "--noinput"], ["seed_demo"], ["seed_demo"], ["test"]):
        subprocess.run([sys.executable, "manage.py", *command], cwd=destination, check=True)
    print(f'& "{sys.executable}" "{destination / "manage.py"}" runserver 127.0.0.1:8001')


if __name__ == "__main__":
    main()
