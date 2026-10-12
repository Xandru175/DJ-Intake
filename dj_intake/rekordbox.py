"""Reading the rekordbox 6 library. Writes live in the steps that need them."""

import shutil
import tempfile
from pathlib import Path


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


def collection_files() -> list[Path]:
    """Every file in the rekordbox collection that still exists, read from a copy of the database."""
    from pyrekordbox import Rekordbox6Database

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        database = db_path()
        shutil.copy2(database, copy)  # never read the live file while rekordbox may be writing it
        db = Rekordbox6Database(path=str(copy))
        try:
            files = [local_path(c.FolderPath, database) for c in db.get_content().all() if c.FolderPath]
        finally:
            db.close()
            db.engine.dispose()  # release the file so the copy can be deleted
    return [f for f in files if f.is_file()]
