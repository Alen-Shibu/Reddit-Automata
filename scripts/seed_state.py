"""Publish the local SQLite file and encrypted CV files to a private state branch."""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_git(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(folder), *args], check=check, capture_output=True, text=True)


def main() -> int:
    database = ROOT / "data" / "opportunity_radar.db"
    encrypted_cvs = ROOT / "cv_uploads"
    if not database.is_file():
        print("Local database not found. Import your CV first, then run this command again.", file=sys.stderr)
        return 1
    remote = run_git(ROOT, "remote", "get-url", "origin", check=False)
    if remote.returncode:
        print("Add your private GitHub repository as the 'origin' remote first.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="opportunity-radar-state-") as temp:
        clone = Path(temp) / "state"
        result = subprocess.run(["git", "clone", "--no-checkout", remote.stdout.strip(), str(clone)], capture_output=True, text=True)
        if result.returncode:
            print("Could not clone origin. Check that you are signed into GitHub in Git.", file=sys.stderr)
            return 1
        has_branch = run_git(clone, "ls-remote", "--exit-code", "--heads", "origin", "tracker-state", check=False)
        if has_branch.returncode == 0:
            run_git(clone, "switch", "--track", "-c", "tracker-state", "origin/tracker-state")
        else:
            run_git(clone, "switch", "--orphan", "tracker-state")

        for old_file in (clone / "cv_uploads").glob("*"):
            if old_file.is_file():
                old_file.unlink()
        (clone / "data").mkdir(exist_ok=True)
        (clone / "cv_uploads").mkdir(exist_ok=True)
        (clone / "data" / database.name).write_bytes(database.read_bytes())
        if encrypted_cvs.exists():
            for file in encrypted_cvs.iterdir():
                if file.is_file() and file.suffix == ".enc":
                    (clone / "cv_uploads" / file.name).write_bytes(file.read_bytes())
        run_git(clone, "config", "user.name", "Opportunity Radar")
        run_git(clone, "config", "user.email", "opportunity-radar@users.noreply.github.com")
        run_git(clone, "add", "data", "cv_uploads")
        changed = run_git(clone, "diff", "--cached", "--quiet", check=False)
        if changed.returncode == 0:
            print("Tracker state already matches the private state branch.")
            return 0
        run_git(clone, "commit", "-m", "Seed encrypted tracker state")
        run_git(clone, "push", "origin", "HEAD:tracker-state")
    print("Encrypted tracker state saved to the private tracker-state branch.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
