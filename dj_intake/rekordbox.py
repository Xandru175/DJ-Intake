"""Reading the rekordbox 6 library, and the safety around writing it. Writes live in the steps that need them."""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import audio

BACKUPS = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "backups"
KEEP_BACKUPS = 10
SIDE_FILES = ("", "-wal", "-shm")  # the database and the files sqlite keeps beside it


def db_path() -> Path:
    """Where rekordbox 6 keeps master.db, read from rekordbox's own settings, so it works for any user."""
    from pyrekordbox.config import get_config  # slow import, only when needed

    return Path(get_config("rekordbox6")["db_path"])


def local_path(folder_path: str, database: Path) -> Path:
    """A rekordbox file path on this machine. A library kept on an external drive stores the drive
    letter it had when the tracks were added (D:/Music/...), so a missing file is looked for on the
    database's own drive instead."""
    path = Path(folder_path)
    if not path.exists() and path.drive and database.drive and path.drive.upper() != database.drive.upper():
        moved = Path(database.drive + str(path)[len(path.drive):])
        if moved.exists():
            return moved
    return path


def playlist_paths(db) -> dict[str, object]:
    """Every ordinary playlist (not folders or smart playlists) by its path, such as "Neuro / Liquid #1"."""
    lists = db.get_playlist().all()
    by_id = {str(p.ID): p for p in lists}

    def path(p) -> str:
        parent = by_id.get(str(p.ParentID))
        return f"{path(parent)} / {p.Name}" if parent else p.Name

    return {path(p): p for p in lists if p.Attribute == 0}


def playlists() -> list[str]:
    """Playlist paths for the guide, read from a copy of the database."""
    from pyrekordbox import Rekordbox6Database

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        copy_database(db_path(), copy)
        db = Rekordbox6Database(path=str(copy))
        try:
            return sorted(playlist_paths(db), key=str.lower)
        finally:
            db.close()
            db.engine.dispose()


def collection_files() -> list[Path]:
    """Every file in the rekordbox collection that still exists, read from a copy of the database."""
    from pyrekordbox import Rekordbox6Database

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        database = db_path()
        copy_database(database, copy)  # never read the live file while rekordbox may be writing it
        db = Rekordbox6Database(path=str(copy))
        try:
            files = [local_path(c.FolderPath, database) for c in db.get_content().all() if c.FolderPath]
        finally:
            db.close()
            db.engine.dispose()  # release the file so the copy can be deleted
    return [f for f in files if f.is_file()]


def running() -> bool:
    """Rekordbox overwrites its database on exit, so it must be closed while the intake writes it."""
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rekordbox.exe", "/NH"],
                            capture_output=True, text=True, creationflags=audio.CREATE_NO_WINDOW)
    return "rekordbox.exe" in result.stdout.lower()


def closed(ask) -> bool:
    """True once rekordbox is closed. While it is open, asks the user to quit it, until they cancel."""
    while running():
        if not ask("Rekordbox is open. Quit rekordbox, then press Retry to carry on."):
            return False
    return True


def backup(database: Path) -> None:
    """A copy of master.db before every write, keeping the last few."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    copy_database(database, BACKUPS / f"master-{time.strftime('%Y%m%d-%H%M%S')}.db")
    for old in sorted(BACKUPS.glob("master-*.db"))[:-KEEP_BACKUPS]:
        for part in SIDE_FILES:
            Path(str(old) + part).unlink(missing_ok=True)


def copy_database(database: Path, target: Path) -> None:
    """Rekordbox keeps its latest changes in master.db-wal until it tidies up, so the side files come too."""
    for part in SIDE_FILES:
        source = Path(str(database) + part)
        if source.exists():
            shutil.copy2(source, Path(str(target) + part))
