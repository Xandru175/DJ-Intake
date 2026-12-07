"""Makes the SSD a copy of the laptop's music folder and rekordbox database. A scheduled task runs
it every Monday:

    .venv\\Scripts\\python -m dj_intake.music_sync [--dry-run] [--allow-removals]
        [--remove-dropped [--keep=<file>]... | --keep-dropped]

The laptop is the master and the SSD only copies it: rekordbox runs from the laptop's database and
plays the laptop's files. The first run fills the laptop from the SSD, where the music used to
live. After that nothing comes back from the SSD: a file the laptop no longer has, or an SSD copy
that differs from the laptop's, moves to "Music Removed" beside the SSD's music folder.

A track removed from the rekordbox collection since the last sync leaves both folders, but only once
asked, in case rekordbox lost it by mistake: the run lists them and stops. --remove-dropped moves
them to "Library Removed" beside the laptop's music folder (and so the SSD copies to "Music
Removed"), except any named by --keep. --keep-dropped leaves them all. Either way they are not asked
about again. Nothing is deleted.

The database is copied only while rekordbox is closed, after collection tracks still pointing at the
SSD's music folder are repointed at the laptop's copy. A laptop database much smaller than the SSD's
copy is not copied (--allow-smaller-database once checked): rekordbox can end up on its empty default.

Every run lists the collection tracks whose file is not in the laptop's music folder: missing from
it, or kept outside it, where the SSD never gets a copy.

The SSD is found on whatever letter Windows gives it: the one drive, not the laptop's, with "Music"
and "PIONEER\\Master" at its root.

Exit codes: 0 done, 2 SSD not plugged in (or more than one drive looks like it), 3 stopped before removing a lot (rerun with
--allow-removals or --allow-smaller-database once checked), 4 music synced but rekordbox was open,
so the database waits, 5 tracks left the collection (rerun with --remove-dropped or --keep-dropped).
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from . import audio, rekordbox

LAPTOP_MUSIC = Path.home() / "Music" / "Library"
SSD_MUSIC_FOLDER = "Music"  # at the SSD's root, whatever letter Windows gives it
SAMPLER = Path.home() / "Music" / "rekordbox" / "Sampler"  # rekordbox's own sounds, in the collection from install
SSD_DATABASE_FOLDER = Path("PIONEER/Master")  # where rekordbox kept its database before it moved to the laptop
STATE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "music_sync.json"  # what the last run saw
OPTIONS = Path(os.environ.get("APPDATA", Path.home())) / "Pioneer" / "rekordboxAgent" / "storage" / "options.json"
MAX_REMOVED_SHARE = 0.1  # removing more of the SSD's music, or of the collection, than this is flagged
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


def key_in(path: str | Path, root: Path) -> str | None:
    """A path's lower-case key under root, or None for a path outside it."""
    path, root = Path(path).as_posix().lower(), root.as_posix().lower() + "/"
    return path[len(root):] if path.startswith(root) else None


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


class Ssd(NamedTuple):
    music: Path
    database: Path


def find_ssds() -> list[Ssd]:
    """Every drive, other than the laptop's, with both the music folder and rekordbox's old database
    folder at its root: the SSD, on whatever letter Windows gave it this time."""
    laptop = LAPTOP_MUSIC.drive.upper()
    found = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = Path(f"{letter}:/")
        if f"{letter}:" == laptop:
            continue
        try:
            if (root / SSD_MUSIC_FOLDER).is_dir() and (root / SSD_DATABASE_FOLDER).is_dir():
                found.append(Ssd(root / SSD_MUSIC_FOLDER, root / SSD_DATABASE_FOLDER))
        except OSError:  # an empty card reader or a drive that will not answer
            continue
    return found


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8-sig"))  # a hand edit in Windows adds a BOM
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")


def live_database() -> tuple[Path, Path]:
    """Rekordbox's own record of where its database and analysis files are."""
    options = dict(json.loads(OPTIONS.read_text(encoding="utf-8"))["options"])
    return Path(options["db-path"]), Path(options["analysis-data-root-path"])


def laptop_copy(folder_path: str, laptop: Path) -> Path | None:
    """The laptop's copy of a collection track still on the SSD's music folder, whatever letter the
    SSD had when the track was added; None for a track anywhere else."""
    path = folder_path.replace("\\", "/")
    tail = f"/{SSD_MUSIC_FOLDER}/"
    if len(path) > 2 and path[1] == ":" and path[0].upper() != laptop.drive[0].upper() \
            and path[2:].lower().startswith(tail.lower()):
        return laptop / path[2 + len(tail):]
    return None


def track_paths(database: Path) -> list[str]:
    """Every collection track's file path, read from a copy of the database so rekordbox can stay open."""
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copied = Path(folder) / "master.db"
        rekordbox.copy_database(database, copied)
        db = Rekordbox6Database(path=str(copied))
        try:
            return [c.FolderPath for c in db.get_content().all() if c.FolderPath]
        finally:
            db.close()
            db.engine.dispose()  # release the file so the copy can be deleted


class Collection(NamedTuple):
    keys: set[str]  # the tracks in the laptop's music folder
    missing: list[Path]  # where the laptop's music folder should hold a track, but nothing is there
    outside: list[Path]  # tracks whose file lives outside the music folder, so the SSD never gets them


def top_folder(path: Path) -> Path:
    """Two folders down from the user's Music folder ("PioneerDJ/Imported from Device"), not one line
    per album; a path anywhere else, its own folder."""
    music = Path.home() / "Music"
    key = key_in(path, music)
    if key is None:
        return path.parent
    return music.joinpath(*path.relative_to(music).parts[:-1][:2])


def collection(laptop: Path) -> Collection | None:
    """The collection's tracks, by key. A track still on the SSD counts as its laptop copy. None when
    the database cannot be read."""
    try:
        database, _ = live_database()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not database.is_file():
        return None
    found = Collection(set(), [], [])
    for path in track_paths(database):
        target = laptop_copy(path, laptop) or Path(path)
        key = key_in(target, laptop)
        if key is None:
            if key_in(target, SAMPLER) is None:
                found.outside.append(target)
            continue
        found.keys.add(key)
        if not target.is_file():
            found.missing.append(target)
    return found


def drop_tracks(laptop: Path, before: list[str] | None, now: set[str] | None, args: list[str],
                dry_run: bool) -> set[str]:
    """Files whose track was in the collection at the last sync and is not now. Returns the keys
    moved out, which the SSD then follows."""
    if before is None or now is None:
        return set()
    left = scan(laptop)
    gone = [left[key] for key in sorted(set(before) - now) if key in left]
    if not gone:
        return set()
    if "--keep-dropped" in args:
        print(f"Kept {len(gone)} files whose tracks left the collection. They are not asked about again.")
        return set()
    if "--remove-dropped" not in args:
        lines = "\n".join(f"  {laptop / f.rel}" for f in gone)
        warning = (f"\nThat is {len(gone)} of the {len(before)} tracks the collection had: check rekordbox "
                   "opened the right database." if len(gone) > MAX_REMOVED_SHARE * len(before) else "")
        raise Stop(f"{len(gone)} tracks left the rekordbox collection since the last sync:\n{lines}{warning}\n"
                   "Run again with --remove-dropped to take them out of the music folder and off the SSD "
                   "(adding --keep=<file> for any to keep), or with --keep-dropped to leave them all.", 5)
    keep = {key_in(a.split("=", 1)[1], laptop) or a.split("=", 1)[1].replace("\\", "/").lower()
            for a in args if a.startswith("--keep=")}
    removing = [f for f in gone if f.rel.lower() not in keep]
    if not dry_run:
        for f in removing:
            remove(laptop, f.rel)
    print(f"{'Would move' if dry_run else 'Moved'} {len(removing)} files whose tracks left the collection "
          f"to {removed_folder(laptop)}, kept {len(gone) - len(removing)}.")
    return {f.rel.lower() for f in removing}


def seed(laptop: Path, ssd: Path, left: dict[str, File], right: dict[str, File], state: dict,
         dry_run: bool) -> None:
    """The first run only: the music used to live on the SSD, so the laptop starts as a copy of it."""
    missing = [f for key, f in right.items() if key not in left]
    if not dry_run:
        for f in missing:
            copy(ssd / f.rel, laptop / f.rel)
        state["seeded"] = time.strftime("%Y-%m-%d")
        save_state(state)
    left.update((f.rel.lower(), f) for f in missing)  # copy2 keeps sizes and times, so these now match
    print(f"{'Would fill' if dry_run else 'Filled'} the laptop with {len(missing)} files from the SSD (first run).")


def sync_music(laptop: Path, ssd: Path, state: dict, dropped: set[str], dry_run: bool,
               allow_removals: bool) -> None:
    if not dry_run:
        laptop.mkdir(parents=True, exist_ok=True)
    left, right = scan(laptop), scan(ssd)
    for key in dropped:  # already moved out, or would be in a dry run
        left.pop(key, None)
    if "seeded" not in state:
        seed(laptop, ssd, left, right, state, dry_run)
    if not left:
        raise Stop(f"The laptop's music folder {laptop} is empty, so nothing was synced. Check it.", 3)

    to_ssd, replaced = [], []
    for key, l in left.items():
        r = right.get(key)
        if r is None:
            to_ssd.append(l)
        elif l.size != r.size or abs(l.mtime - r.mtime) > SAME_TIME:
            to_ssd.append(l)
            replaced.append(r)
    removals = [r for key, r in right.items() if key not in left]
    unasked = [f for f in removals if f.rel.lower() not in dropped]

    if unasked and not allow_removals and len(unasked) > MAX_REMOVED_SHARE * len(right):
        lines = "\n".join(f"  {ssd / f.rel}" for f in unasked)
        raise Stop(f"Stopped: {len(unasked)} files on the SSD are not on the laptop and would move to "
                   f"Removed:\n{lines}\nRun again with --allow-removals if that is right.", 3)

    if not dry_run:
        for f in replaced + removals:
            remove(ssd, f.rel)
        for f in to_ssd:
            copy(laptop / f.rel, ssd / f.rel)

    print(f"{'Would copy' if dry_run else 'Copied'} {len(to_ssd)} files to the SSD "
          f"({len(replaced)} of them replaced a different SSD copy, now in Removed).")
    if len(removals) > len(unasked):
        print(f"{'Would move' if dry_run else 'Moved'} {len(removals) - len(unasked)} SSD copies of those "
              "tracks to Removed with them.")
    for f in unasked:
        print(f"{'Would move' if dry_run else 'Moved'} to Removed (not on the laptop): {ssd / f.rel}")


def move_track(db, content, target: Path) -> bool:
    """Points a collection track at target. Its analysis files carry the path too and change with it
    when pyrekordbox can read them. Some newer ones it cannot, and then only the database changes,
    which is what rekordbox finds the file by. False when only the database changed."""
    from construct import ConstructError

    try:
        db.update_content_path(content, target, commit=False)
        return True
    except (ConstructError, OSError):  # raised while reading the analysis files, before anything changed
        old, path = content.FolderPath, target.as_posix()
        content.FolderPath = path
        if content.OrgFolderPath == old:
            content.OrgFolderPath = path
        content.FileNameL = target.name
        return False


def repoint(database: Path, laptop: Path, dry_run: bool) -> None:
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    if not dry_run:
        rekordbox.backup(database)
    db = Rekordbox6Database(path=str(database))
    moved, database_only = 0, 0
    try:
        for content in db.get_content().all():
            target = laptop_copy(content.FolderPath or "", laptop)
            if target is None or not target.is_file():  # sync() has already warned about a missing one
                continue
            moved += 1
            if not dry_run and not move_track(db, content, target):
                database_only += 1
        if moved and not dry_run:
            db.commit()
    finally:
        db.close()
        db.engine.dispose()
    if moved:
        print(f"{'Would repoint' if dry_run else 'Repointed'} {moved} collection tracks at the laptop's copy"
              + (f" ({database_only} in the database only: pyrekordbox cannot read their analysis files)."
                 if database_only else "."))


def copy_database(database: Path, share: Path, target: Path, dry_run: bool) -> None:
    if dry_run:
        print(f"Would copy the database to {target}.")
        return
    target.mkdir(parents=True, exist_ok=True)
    latest = target / "master.db"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for part in rekordbox.SIDE_FILES:  # an old -wal left beside the new database would be read into it
        old = Path(str(latest) + part)
        if old.exists():
            os.replace(old, target / f"master-{stamp}.db{part}")
    rekordbox.copy_database(database, latest)
    for old in sorted(target.glob("master-*.db"))[:-KEEP_DATABASE_COPIES]:
        for part in rekordbox.SIDE_FILES:
            Path(str(old) + part).unlink(missing_ok=True)
    result = subprocess.run(["robocopy", str(share), str(target / "share"), "/E", "/R:1", "/W:1",
                             "/NFL", "/NDL", "/NJH", "/NJS", "/NP"],
                            capture_output=True, text=True, creationflags=audio.CREATE_NO_WINDOW)
    if result.returncode >= 8:  # robocopy's codes below 8 all mean the copy went through
        raise Stop(f"The analysis files did not copy to the SSD:\n{result.stdout}", 4)
    print(f"Copied the database and its analysis files to {target}.")


def sync_database(laptop: Path, ssd: Ssd, args: list[str], dry_run: bool) -> None:
    try:
        database, share = live_database()
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop(f"Rekordbox's settings ({OPTIONS}) do not say where its database is, "
                   "so the database waits. Open and close rekordbox once, then run again.", 4)
    if database.drive.upper() == ssd.music.drive.upper():
        print(f"Rekordbox's database is still on the SSD ({database}), so it was left alone. "
              "Move it to the laptop in rekordbox's preferences, then run again.")
        return
    latest = ssd.database / "master.db"
    if latest.is_file() and "--allow-smaller-database" not in args:
        ours, theirs = len(track_paths(database)), len(track_paths(latest))
        if ours < (1 - MAX_REMOVED_SHARE) * theirs:
            raise Stop(f"Music is synced, but the laptop's database has {ours} tracks and the SSD's copy has "
                       f"{theirs}: rekordbox may be on the wrong database, so it was not copied. Run again with "
                       "--allow-smaller-database only if the smaller one is right.", 3)
    if rekordbox.running():
        raise Stop("Music is synced, but rekordbox is open, so the database waits. "
                   "Quit rekordbox and run again.", 4)
    repoint(database, laptop, dry_run)
    copy_database(database, share, ssd.database, dry_run)


def sync(args: list[str]) -> None:
    dry_run = "--dry-run" in args
    ssds = find_ssds()
    if not ssds:
        raise Stop(f"No drive has the SSD's {SSD_MUSIC_FOLDER} and {SSD_DATABASE_FOLDER} folders at its root. "
                   "Plug the SSD in and run again.", 2)
    if len(ssds) > 1:
        raise Stop(f"More than one drive looks like the SSD ({', '.join(s.music.drive for s in ssds)}), "
                   "so nothing was synced. Unplug the others and run again.", 2)
    ssd = ssds[0]
    print(f"The SSD is {ssd.music.drive}")
    state = load_state()
    tracks = collection(LAPTOP_MUSIC)
    if tracks is None:
        print("Rekordbox's database could not be read, so no files were checked against the collection.")
    else:
        for path in tracks.missing:
            print(f"In the collection but not in the music folder: {path}")
        if tracks.outside:
            print(f"{len(tracks.outside)} collection tracks are outside the music folder, so not on the SSD:")
            folders = Counter(top_folder(path) for path in tracks.outside)
            for folder, count in sorted(folders.items()):
                print(f"  {count} in {folder}")
    keys = tracks.keys if tracks else None
    dropped = drop_tracks(LAPTOP_MUSIC, state.get("collection"), keys, args, dry_run)
    sync_music(LAPTOP_MUSIC, ssd.music, state, dropped, dry_run, "--allow-removals" in args)
    if keys is not None and not dry_run:
        state["collection"] = sorted(keys)
        save_state(state)
    sync_database(LAPTOP_MUSIC, ssd, args, dry_run)


def main(args: list[str]) -> int:
    import pyrekordbox  # noqa: F401  it sets its log level when imported, so quieten it after

    logging.getLogger("pyrekordbox").setLevel(logging.ERROR)  # its notes on missing side files are noise here
    try:
        sync(args)
    except Stop as stop:
        print(stop)
        return stop.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
