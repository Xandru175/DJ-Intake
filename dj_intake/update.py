"""New versions from the GitHub releases page.

The app asks GitHub for the newest release when it opens. If it is newer than VERSION, the first page
offers it. Settings live in the app data folder, so every way of updating keeps them.

The downloaded app fetches the release's zip, a few hundred kilobytes, and keeps its dj_intake folder in the app
data folder: packaging/launch.py runs the newest one it finds. When the release needs other packages (another
RUNTIME number), Windows gets the new installer, which runs by itself, and a Mac the download page.

A copy run from source swaps the dj_intake folder and the files beside it for the new ones, runs setup for any new
packages, and opens the app again. .venv and tools are never touched.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import RUNTIME, VERSION, system

REPO = "Xandru175/DJ-Intake"
APP_FOLDER = Path(__file__).resolve().parent.parent
CODE = system.DATA / "code"  # where launch.py looks for newer copies of dj_intake
INSTALLER = "DJ-Intake-Windows.exe"
KEPT = {".venv", "tools", ".git"}  # never replaced or removed by an update


def number(tag: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in tag.lstrip("vV").split("."))
    except ValueError:
        return ()


def newest() -> dict | None:
    """The newest release if it is newer than this copy and has a zip: {version, url, installer}, else None."""
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                     headers={"User-Agent": "DJ-Intake", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            release = json.load(response)
    except Exception:  # offline, rate-limited or no release yet
        return None
    if number(release.get("tag_name", "")) <= number(VERSION):
        return None
    files = {a.get("name", ""): a["browser_download_url"] for a in release.get("assets", [])}
    zips = [url for name, url in files.items() if name.endswith(".zip")]
    if not zips:
        return None
    return {"version": release["tag_name"].lstrip("vV"), "url": zips[0], "installer": files.get(INSTALLER)}


def install(newer: dict) -> bool:
    """Bring in the release newest() found and open it. The caller closes this copy straight after.

    False when it has to be downloaded by hand. Raises if something fails, with this copy as it was.
    """
    if not system.PACKAGED:
        if (APP_FOLDER / ".git").exists():
            raise RuntimeError("This copy is a git checkout: update it with git pull.")
        _install_source(newer["url"])
        return True
    with tempfile.TemporaryDirectory() as folder:
        archive = _fetch(newer["url"], Path(folder) / "release.zip")
        with zipfile.ZipFile(archive) as z:
            inside = next(n for n in z.namelist() if n.endswith("dj_intake/__init__.py"))
            needs = re.search(r"RUNTIME = (\d+)", z.read(inside).decode("utf-8"))
            if needs and int(needs.group(1)) == RUNTIME:
                z.extractall(folder)
                _keep_code(Path(folder) / inside.removesuffix("/__init__.py"), newer["version"])
                subprocess.Popen([sys.executable], start_new_session=system.MAC)
                return True
    if system.MAC or not newer["installer"]:
        return False
    setup = _fetch(newer["installer"], Path(tempfile.gettempdir()) / INSTALLER)
    subprocess.Popen([str(setup), "/SILENT"])
    return True


def _keep_code(new: Path, version: str) -> None:
    """Put a dj_intake folder where launch.py finds it, in one move so it is never seen half there."""
    target, arriving = CODE / version, CODE / f"{version}.arriving"
    for folder in (target, arriving):
        shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(new, arriving / "dj_intake")
    arriving.rename(target)
    for old in CODE.iterdir():
        if old != target and old != CODE / VERSION:  # the running copy may still have files open
            shutil.rmtree(old, ignore_errors=True)


def _fetch(url: str, target: Path) -> Path:
    request = urllib.request.Request(url, headers={"User-Agent": "DJ-Intake"})
    with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as out:
        shutil.copyfileobj(response, out)
    return target


def _install_source(url: str) -> None:
    """Swap this copy for the release at url, then run setup and reopen the app. A failed swap puts the old files back."""
    with tempfile.TemporaryDirectory() as folder:
        archive = _fetch(url, Path(folder) / "release.zip")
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
