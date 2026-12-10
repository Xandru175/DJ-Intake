"""Every file asked of Soulseek, with the playlist track it was for, kept between runs.

A file can finish after its run has given up on it and ended. The next run picks it up from the
downloads folder, and this note sends it to its own playlist, named as its own track, instead of the
playlist being run then.
"""

import json
import time
from pathlib import Path, PureWindowsPath

from . import system

FILE = system.DATA / "requested.json"
KEEP_DAYS = 30  # a request this old that never arrived is forgotten


def note(remote: str, playlist: str, artist: str, title: str) -> None:
    notes = _load()
    notes[PureWindowsPath(remote).name.lower()] = {"playlist": playlist, "artist": artist, "title": title,
                                                    "at": time.time()}
    _save(notes)


def arrived(files: list[Path]) -> dict[Path, dict]:
    """The request behind each of these downloaded files, where there is one. A request whose file was picked
    up on an earlier run and has since left the downloads folder is done, and is forgotten."""
    notes = _load()
    names = {f.name.lower(): f for f in files}
    old = time.time() - KEEP_DAYS * 86400
    notes = {name: n for name, n in notes.items() if name in names or not n.get("seen") and n["at"] > old}
    found = {}
    for name, n in notes.items():
        if name in names:
            n["seen"] = True
            found[names[name]] = n
    _save(notes)
    return found


def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(notes: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(notes, indent=1, ensure_ascii=False), encoding="utf-8")
