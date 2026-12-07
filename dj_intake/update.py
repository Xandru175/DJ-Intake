"""New versions from the GitHub releases page.

The app asks GitHub for the newest release when it opens. If it is newer than VERSION, the stage list
offers it. Updating downloads the release zip, swaps the dj_intake folder and the files beside it for
the new ones (settings live in the app data folder and are kept), runs setup for any new packages, and opens
the app again. .venv and tools are never touched.
"""

import json
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION, system

REPO = "Xandru175/DJ-Intake"
APP_FOLDER = Path(__file__).resolve().parent.parent
KEPT = {".venv", "tools", ".git"}  # never replaced or removed by an update


def number(tag: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in tag.lstrip("vV").split("."))
    except ValueError:
        return ()


def newest() -> dict | None:
    """The newest release if it is newer than this copy and has a zip: {version, url, notes}, else None."""
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                     headers={"User-Agent": "DJ-Intake", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            release = json.load(response)
    except Exception:  # offline, rate-limited or no release yet
        return None
    if number(release.get("tag_name", "")) <= number(VERSION):
        return None
    zips = [a for a in release.get("assets", []) if a.get("name", "").endswith(".zip")]
    if not zips:
        return None
    return {"version": release["tag_name"].lstrip("vV"), "url": zips[0]["browser_download_url"],
            "notes": release.get("body") or ""}


def install(url: str) -> None:
    """Swap this copy for the release at url, then run setup and reopen the app.

    The caller closes the app straight after. Raises if the download or the swap fails; a failed swap
    puts the old files back.
    """
    if (APP_FOLDER / ".git").exists():
        raise RuntimeError("This copy is a git checkout: update it with git pull.")
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "release.zip"
        request = urllib.request.Request(url, headers={"User-Agent": "DJ-Intake"})
        with urllib.request.urlopen(request, timeout=120) as response, archive.open("wb") as out:
            shutil.copyfileobj(response, out)
        unpacked = Path(folder) / "unpacked"
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
        tops = list(unpacked.iterdir())
        new = tops[0] if len(tops) == 1 and tops[0].is_dir() else unpacked
        if not (new / "dj_intake").is_dir():
            raise RuntimeError("The release zip has no dj_intake folder.")
        _swap(new)
    if system.MAC:  # unzipping drops the scripts' run permission; setup's output goes to a log
        for script in APP_FOLDER.glob("*.command"):
            script.chmod(0o755)
        system.DATA.mkdir(parents=True, exist_ok=True)
        log = open(system.DATA / "update.log", "w", encoding="utf-8")
        subprocess.Popen(["bash", "-c", "bash Setup.command && bash DJ-Intake.command"], cwd=APP_FOLDER,
                         stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    else:
        subprocess.Popen(["cmd", "/c", "Setup.bat && DJ-Intake.bat"], cwd=APP_FOLDER,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)


def _swap(new: Path) -> None:
    """Move every old item aside, move the new ones in, then delete the old; any failure moves the old ones back."""
    aside = APP_FOLDER / ".old-version"
    shutil.rmtree(aside, ignore_errors=True)
    aside.mkdir()
    moved, placed = [], []
    try:
        for item in list(APP_FOLDER.iterdir()):
            if item.name in KEPT or item == aside:
                continue
            item.rename(aside / item.name)
            moved.append(item.name)
        for item in new.iterdir():
            if item.name not in KEPT:
                shutil.move(str(item), APP_FOLDER / item.name)
                placed.append(item.name)
    except Exception:
        for name in placed:
            target = APP_FOLDER / name
            shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink(missing_ok=True)
        for name in moved:
            (aside / name).rename(APP_FOLDER / name)
        raise
    shutil.rmtree(aside, ignore_errors=True)
