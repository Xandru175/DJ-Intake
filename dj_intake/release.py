"""Publish a new version: friends' apps offer it the next time they open, and the download page gives it.

    .venv\\Scripts\\python -m dj_intake.release 1.1.0 "What changed, in a line or two"

Needs a clean tree on main and the GitHub CLI signed in. Sets VERSION, commits, tags, and pushes main and the
tag. The tag sets off .github/workflows/release.yml, which builds the Windows and Mac downloads and then makes the
GitHub release, so nobody is offered a version whose files are not there yet. This waits for it and says how it
went. GitHub counts each download on the release page.
"""

import re
import subprocess
import sys
import time
from pathlib import Path

from . import RUNTIME, VERSION
from .update import number

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "dj_intake" / "__init__.py"
RUNTIME_FILES = ("requirements.txt", "packaging")  # a change in these needs a new RUNTIME number


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def main(version: str, notes: str) -> None:
    if not number(version) or number(version) <= number(VERSION):
        sys.exit(f"{version} must be a number like 1.2.0, above {VERSION}.")
    if git("status", "--porcelain"):
        sys.exit("Commit or set aside your changes first.")
    if git("branch", "--show-current") != "main":
        sys.exit("Release from main.")
    last = f"v{VERSION}"
    before = re.search(r"RUNTIME = (\d+)", git("show", f"{last}:dj_intake/__init__.py"))
    if git("diff", "--name-only", last, "--", *RUNTIME_FILES) and before and int(before.group(1)) == RUNTIME:
        sys.exit("requirements.txt or packaging changed: raise RUNTIME in dj_intake/__init__.py and commit it first.")
    text = INIT.read_text(encoding="utf-8")
    INIT.write_text(re.sub(r'VERSION = "[^"]*"', f'VERSION = "{version}"', text), encoding="utf-8")
    tag = f"v{version}"
    git("commit", "-am", f"Version {version}")
    git("tag", "-a", tag, "-m", notes)
    git("push", "origin", "main", tag)
    print(f"Pushed {tag}. Building the downloads, about 15 minutes.", flush=True)
    run = ""
    while not run:  # GitHub takes a moment to start it
        time.sleep(5)
        run = gh("run", "list", "--workflow", "release.yml", "--branch", tag, "--json", "databaseId",
                 "--jq", ".[0].databaseId // empty")
    if subprocess.run(["gh", "run", "watch", run, "--exit-status", "--interval", "30"], cwd=ROOT,
                      stdout=subprocess.DEVNULL).returncode:
        sys.exit(f"The build failed, so nothing was released: gh run view {run} --log-failed")
    print(f"Released {version}.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
