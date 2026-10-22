"""Keeps the music folder on the laptop and the one on the SSD the same, and the SSD's copy of the
rekordbox database up to date. A scheduled task runs it every Monday:

    .venv\\Scripts\\python -m dj_intake.music_sync [--dry-run] [--allow-removals]

The laptop is the master: rekordbox runs from the laptop's database and plays the laptop's files.
Music goes both ways. A file on one side only is copied across, unless it was on both sides at the
last sync, which means it was deleted: then the other copy moves to that side's Removed folder.
Two copies that differ: the newer one wins and the older moves to Removed. Nothing is deleted.
The database goes one way, laptop to SSD, and only while rekordbox is closed. Collection tracks
still pointing at the SSD's music folder are first repointed at the laptop's copy.

Exit codes: 0 done, 2 SSD not plugged in, 3 stopped before removing a lot (rerun with
--allow-removals once checked), 4 music synced but rekordbox was open, so the database waits.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

from . import audio, rekordbox

LAPTOP_MUSIC = Path.home() / "Music" / "Library"
SSD_MUSIC = Path("F:/Music")
SSD_DATABASE = Path("F:/PIONEER/Master")  # where rekordbox kept its database before it moved to the laptop
STATE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "music_sync.json"
OPTIONS = Path(os.environ.get("APPDATA", Path.home())) / "Pioneer" / "rekordboxAgent" / "storage" / "options.json"
MAX_REMOVED_SHARE = 0.1  # a run that would remove more of the library than this stops and asks
KEEP_DATABASE_COPIES = 4  # earlier databases kept on the SSD beside the latest
SAME_TIME = 2.0  # seconds: FAT drives store modified times to the nearest two seconds
JUNK = {"desktop.ini", "thumbs.db"}


class File(NamedTuple):
    rel: str
    size: int
    mtime: float


class Stop(Exception):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def scan(root: Path) -> dict[str, File]:
    """Every file under root by its lower-case relative path, since Windows ignores case."""
    files = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in names:
            if name.startswith(".") or name.lower() in JUNK or name.endswith(".partial"):
                continue
            path = Path(folder) / name
            stat = path.stat()
            rel = path.relative_to(root).as_posix()
            files[rel.lower()] = File(rel, stat.st_size, stat.st_mtime)
    return files


def removed_folder(root: Path) -> Path:
    """Beside the music folder, not in it, so nothing that reads the library finds removed tracks."""
    return root.with_name(root.name + " Removed") / time.strftime("%Y-%m-%d")


def copy(source: Path, target: Path) -> None:
    """Through a .partial file, so a copy cut short by unplugging the SSD never looks finished."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    shutil.copy2(source, partial)
    os.replace(partial, target)


def remove(root: Path, rel: str) -> None:
    target = removed_folder(root) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    while target.exists():
        target = target.with_stem(target.stem + " (again)")
    shutil.move(root / rel, target)


def load_state() -> set[str]:
    try:
        return set(json.loads(STATE.read_text(encoding="utf-8"))["both"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()  # no record: nothing counts as deleted, so the first sync only adds


def save_state(both: set[str]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"both": sorted(both)}, indent=1), encoding="utf-8")


def sync_music(laptop: Path, ssd: Path, dry_run: bool, allow_removals: bool) -> None:
    if not ssd.is_dir():
        raise Stop(f"The SSD's music folder {ssd} is not there. Plug the SSD in and run again.", 2)
    laptop.mkdir(parents=True, exist_ok=True)
    left, right = scan(laptop), scan(ssd)
    last = load_state()
    if last and (not left or not right):
        raise Stop(f"{laptop if not left else ssd} is empty, so nothing was synced. Check the folder.", 3)

    to_ssd, to_laptop, removals, replaced = [], [], [], []  # removals and replaced: (root, file) to move
    for key in sorted(left.keys() | right.keys()):
        l, r = left.get(key), right.get(key)
        if l and r:
            if l.size == r.size and abs(l.mtime - r.mtime) <= SAME_TIME:
                continue
            if l.mtime > r.mtime:
                to_ssd.append(l)
                replaced.append((ssd, r))
            else:
                to_laptop.append(r)
                replaced.append((laptop, l))
        elif l:
            if key in last:
                removals.append((laptop, l))
            else:
                to_ssd.append(l)
        elif key in last:
            removals.append((ssd, r))
        else:
            to_laptop.append(r)

    if removals and not allow_removals and len(removals) > MAX_REMOVED_SHARE * len(last):
        lines = "\n".join(f"  {root / f.rel}" for root, f in removals)
        raise Stop(f"Stopped: {len(removals)} files would move to Removed, deleted on the other side:\n"
                   f"{lines}\nRun again with --allow-removals if that is right.", 3)

    if not dry_run:
        for root, f in replaced:
            remove(root, f.rel)
        for f in to_ssd:
            copy(laptop / f.rel, ssd / f.rel)
        for f in to_laptop:
            copy(ssd / f.rel, laptop / f.rel)
        for root, f in removals:
            remove(root, f.rel)
        save_state(scan(laptop).keys() & scan(ssd).keys())

    verb = "Would copy" if dry_run else "Copied"
    print(f"{verb} {len(to_ssd)} to the SSD and {len(to_laptop)} to the laptop "
          f"({len(replaced)} of them replaced an older copy, now in Removed).")
    for root, f in removals:
        print(f"{'Would move' if dry_run else 'Moved'} to Removed (deleted on the other side): {root / f.rel}")


def live_database() -> tuple[Path, Path]:
    """Rekordbox's own record of where its database and analysis files are."""
    options = dict(json.loads(OPTIONS.read_text(encoding="utf-8"))["options"])
    return Path(options["db-path"]), Path(options["analysis-data-root-path"])


def laptop_copy(folder_path: str, laptop: Path) -> Path | None:
    """The laptop's copy of a collection track still on the SSD's music folder, whatever letter the
    SSD had when the track was added; None for a track anywhere else."""
    path = folder_path.replace("\\", "/")
    tail = SSD_MUSIC.as_posix()[2:] + "/"  # "/Music/"
    if len(path) > 2 and path[1] == ":" and path[0].upper() != laptop.drive[0].upper() \
            and path[2:].lower().startswith(tail.lower()):
        return laptop / path[2 + len(tail):]
    return None


def repoint(database: Path, laptop: Path, dry_run: bool) -> None:
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    if not dry_run:
        rekordbox.backup(database)
    db = Rekordbox6Database(path=str(database))
    moved, missing = 0, []
    try:
        for content in db.get_content().all():
            target = laptop_copy(content.FolderPath or "", laptop)
            if target is None:
                continue
            if not target.is_file():
                missing.append(content.FolderPath)
            elif not dry_run:
                db.update_content_path(content, target, commit=False)
                moved += 1
            else:
                moved += 1
        if moved and not dry_run:
            db.commit()
    finally:
        db.close()
        db.engine.dispose()
    if moved:
        print(f"{'Would repoint' if dry_run else 'Repointed'} {moved} collection tracks at the laptop's copy.")
    for path in missing:
        print(f"In the collection but on neither side: {path}")


def copy_database(database: Path, share: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"Would copy the database to {SSD_DATABASE}.")
        return
    SSD_DATABASE.mkdir(parents=True, exist_ok=True)
    latest = SSD_DATABASE / "master.db"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for part in rekordbox.SIDE_FILES:  # an old -wal left beside the new database would be read into it
        old = Path(str(latest) + part)
        if old.exists():
            os.replace(old, SSD_DATABASE / f"master-{stamp}.db{part}")
    rekordbox.copy_database(database, latest)
    for old in sorted(SSD_DATABASE.glob("master-*.db"))[:-KEEP_DATABASE_COPIES]:
        for part in rekordbox.SIDE_FILES:
            Path(str(old) + part).unlink(missing_ok=True)
    result = subprocess.run(["robocopy", str(share), str(SSD_DATABASE / "share"), "/E", "/R:1", "/W:1",
                             "/NFL", "/NDL", "/NJH", "/NJS", "/NP"],
                            capture_output=True, text=True, creationflags=audio.CREATE_NO_WINDOW)
    if result.returncode >= 8:  # robocopy's codes below 8 all mean the copy went through
        raise Stop(f"The analysis files did not copy to the SSD:\n{result.stdout}", 4)
    print(f"Copied the database and its analysis files to {SSD_DATABASE}.")


def sync_database(laptop: Path, dry_run: bool) -> None:
    try:
        database, share = live_database()
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop(f"Rekordbox's settings ({OPTIONS}) do not say where its database is, "
                   "so the database waits. Open and close rekordbox once, then run again.", 4)
    if database.drive.upper() == SSD_MUSIC.drive.upper():
        print(f"Rekordbox's database is still on the SSD ({database}), so it was left alone. "
              "Move it to the laptop in rekordbox's preferences, then run again.")
        return
    if rekordbox.running():
        raise Stop("Music is synced, but rekordbox is open, so the database waits. "
                   "Quit rekordbox and run again.", 4)
    repoint(database, laptop, dry_run)
    copy_database(database, share, dry_run)


def main(args: list[str]) -> int:
    dry_run = "--dry-run" in args
    try:
        sync_music(LAPTOP_MUSIC, SSD_MUSIC, dry_run, "--allow-removals" in args)
        sync_database(LAPTOP_MUSIC, dry_run)
    except Stop as stop:
        print(stop)
        return stop.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
