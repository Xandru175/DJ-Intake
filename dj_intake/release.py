"""Publish a new version: friends' apps offer it the next time they open.

    .venv\\Scripts\\python -m dj_intake.release 1.1.0 "What changed, in a line or two"

Needs a clean tree on main and the GitHub CLI signed in. Sets VERSION, commits, tags, pushes main and
the tag, then makes a GitHub release with the zip friends download. GitHub counts each download of
that zip on the release page.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import VERSION
from .update import number

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "dj_intake" / "__init__.py"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def main(version: str, notes: str) -> None:
    if not number(version) or number(version) <= number(VERSION):
        sys.exit(f"{version} must be a number like 1.2.0, above {VERSION}.")
    if git("status", "--porcelain"):
        sys.exit("Commit or set aside your changes first.")
    if git("branch", "--show-current") != "main":
        sys.exit("Release from main.")
    text = INIT.read_text(encoding="utf-8")
    INIT.write_text(re.sub(r'VERSION = "[^"]*"', f'VERSION = "{version}"', text), encoding="utf-8")
    tag = f"v{version}"
    git("commit", "-am", f"Version {version}")
    git("tag", tag)
    git("push", "origin", "main", tag)
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / f"DJ-Intake-{version}.zip"
        git("archive", "--format=zip", "--prefix=DJ-Intake/", "-o", str(archive), tag)
        subprocess.run(["gh", "release", "create", tag, str(archive), "--title", f"DJ Intake {version}",
                        "--notes", notes], cwd=ROOT, check=True)
    print(f"Released {version}.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
