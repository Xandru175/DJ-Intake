"""The intake's working folder and what lives in it. Setup.bat creates it.

It starts in the user's Music folder, which every Windows PC has, and the guide's Downloads folder
field moves it.
"""

import json
import os
from pathlib import Path

SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "settings.json"
DEFAULT = Path.home() / "Music" / "DJ Intake"


def use(folder: Path) -> None:
    """Point every working path at folder."""
    global ROOT, COMPLETE, INCOMPLETE, REJECTED, WISHLIST, XML
    ROOT = Path(folder)
    COMPLETE = ROOT / "Complete"  # Soulseek download folder; the intake picks up from here
    INCOMPLETE = ROOT / "Incomplete"  # Soulseek downloads in progress; never read by the intake
    REJECTED = ROOT / "Rejected"  # files you chose not to keep, one subfolder per reason
    WISHLIST = ROOT / "Wishlist.txt"  # playlist tracks not in the library yet
    XML = ROOT / "DJ-Intake.xml"  # what rekordbox imports


def free_name(path: Path) -> Path:
    """path, or path with (2), (3)... before the extension if that name is taken. Nothing is overwritten."""
    n, candidate = 2, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def saved() -> Path:
    try:
        return Path(json.loads(SETTINGS.read_text(encoding="utf-8"))["work_folder"])
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT


def create() -> None:
    for folder in (COMPLETE, INCOMPLETE, REJECTED):
        folder.mkdir(parents=True, exist_ok=True)
        print(f"Folder ready: {folder}")


use(saved())

if __name__ == "__main__":
    create()
