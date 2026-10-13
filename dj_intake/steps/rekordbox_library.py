"""Puts the run's tracks straight into the rekordbox collection and the run's playlist.

The playlist is the one picked or typed on the wishlist row (an existing one is added to, a new
name is made at the top level), or one named after the day. Tracks you already have go in it too. Rekordbox must be closed,
since it overwrites its database on exit: the run asks you to quit it, and if you cancel, tracks
wait and go in on a later run.
The database is backed up before every write.
"""

import json
import os
import time
from pathlib import Path

from . import Context, Step
from .. import audio, rekordbox

PENDING = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "rekordbox_pending.json"


class RekordboxLibrary(Step):
    id = "rekordbox_library"
    title = "Add to rekordbox"
    description = "Adds the tracks to the rekordbox collection and the playlist. Rekordbox must be closed."
    order = 92
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        pending = _load()
        playlist = ctx.shared.get("playlist") or time.strftime("%Y-%m-%d")
        entries = pending.setdefault(playlist, [])
        for path in [str(t.path) for t in ctx.tracks if not t.skip] + ctx.shared.get("owned", []):
            if path not in entries:
                entries.append(path)
        pending = {name: paths for name, paths in pending.items() if paths}
        _save(pending)
        if not pending:
            return
        waiting = sum(len(paths) for paths in pending.values())
        if not rekordbox.closed(ctx.ask):
            ctx.log(f"Rekordbox stayed open, so {waiting} tracks wait. They go in on the next run.")
            return
        added, listed = _apply(pending, ctx.log)
        _save({})
        ctx.log(f"Rekordbox: {added} tracks added to the collection, {listed} put in "
                + ", ".join(pending) + ". They show next time rekordbox opens.")


def _apply(pending: dict[str, list[str]], log) -> tuple[int, int]:
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = rekordbox.db_path()
    rekordbox.backup(database)
    db = Rekordbox6Database(path=str(database))
    added = listed = 0
    try:
        by_path = {rekordbox.local_path(c.FolderPath, database).as_posix().lower(): c
                   for c in db.get_content().all() if c.FolderPath}
        existing = rekordbox.playlist_paths(db)
        for name, paths in pending.items():
            playlist = existing.get(name) or db.create_playlist(name)  # a new name goes at the top level
            existing[name] = playlist
            inside = {str(song.ContentID) for song in playlist.Songs}
            for text in paths:
                path = Path(text)
                if not path.exists():
                    continue
                content = by_path.get(path.as_posix().lower())
                if content is None:
                    try:
                        content = _add(db, path)
                    except Exception as error:  # an unsupported file must not stop the rest
                        log(f"Not added to rekordbox: {path.name} ({error})")
                        continue
                    by_path[path.as_posix().lower()] = content
                    added += 1
                if str(content.ID) not in inside:
                    db.add_to_playlist(playlist, content)
                    inside.add(str(content.ID))
                    listed += 1
        db.commit()
    finally:
        db.close()
        db.engine.dispose()
    return added, listed


def _add(db, path: Path):
    tags = audio.read_tags(path)
    fields = {"Title": tags["title"] or path.stem, "Length": round(tags["duration"])}
    if tags["artist"]:
        artist = db.get_artist(Name=tags["artist"]).first() or db.add_artist(tags["artist"])
        fields["ArtistID"] = artist.ID
    content = db.add_content(path, **fields)
    content.FolderPath = path.as_posix()  # rekordbox's own form, F:/Music/...
    return content


def _load() -> dict:
    try:
        return json.loads(PENDING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(pending: dict) -> None:
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(pending, indent=1, ensure_ascii=False), encoding="utf-8")
