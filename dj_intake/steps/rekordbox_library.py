"""Puts the run's tracks straight into the rekordbox collection and the run's playlist.

The playlist is the one picked or typed on the guide's rekordbox playlist page (an existing one is added to, a new
name is made at the top level), or one named after the day. Tracks you already have go in it too,
as the rekordbox tracks they already are. Rekordbox must be closed, since it overwrites its
database on exit: the run asks you to quit it, and if you cancel, tracks wait and go in on a later
run.

A track you chose to replace is swapped: the new file becomes a new rekordbox track, takes the old
one's place in every playlist and history it was in, and the old one leaves the collection with
its cues. Its file moves to the Replaced folder. Nothing is deleted from disk.
The database is backed up before every write.
"""

import json
import os
import time
from pathlib import Path

from . import Context, Step
from .. import audio, library, rekordbox

PENDING = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "rekordbox_pending.json"
EMPTY = {"playlists": {}, "replace": []}


class RekordboxLibrary(Step):
    id = "rekordbox_library"
    title = "Add to rekordbox"
    description = "Adds the tracks to the rekordbox collection and the playlist. Rekordbox must be closed."
    order = 92
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        pending = _load()
        playlist = ctx.shared.get("playlist") or time.strftime("%Y-%m-%d")
        entries = pending["playlists"].setdefault(playlist, [])
        for path in [str(t.path) for t in ctx.tracks if not t.skip] + ctx.existing():
            if path not in entries:
                entries.append(path)
        for track in ctx.tracks:
            swap = [track.replaces, str(track.path)]
            if track.replaces and not track.skip and swap not in pending["replace"]:
                pending["replace"].append(swap)
        pending["playlists"] = {name: paths for name, paths in pending["playlists"].items() if paths}
        _save(pending)
        if not pending["playlists"] and not pending["replace"]:
            return
        waiting = sum(len(paths) for paths in pending["playlists"].values())
        if not rekordbox.closed(ctx.ask):
            ctx.log(f"Rekordbox stayed open, so {waiting} tracks wait. They go in on the next run.")
            return
        added, listed, replaced = _apply(pending, ctx.log)
        _save(EMPTY)
        for old in replaced:  # still in the music folder when the filing step is off
            library.shared(ctx).retire(Path(old))
        ctx.log(f"Rekordbox: {added} tracks added to the collection, {listed} put in "
                + ", ".join(pending["playlists"]) + (f", {len(replaced)} replaced" if replaced else "")
                + ". They show next time rekordbox opens.")


def _apply(pending: dict, log, database: Path | None = None) -> tuple[int, int, list[str]]:
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = database or rekordbox.db_path()
    rekordbox.backup(database)
    db = Rekordbox6Database(path=str(database))
    added = listed = 0
    replaced = []
    try:
        by_path = {rekordbox.local_path(c.FolderPath, database).as_posix().lower(): c
                   for c in db.get_content().all() if c.FolderPath}
        for old, new in pending["replace"]:  # first, so the new track is in place before the playlists fill
            path = Path(new)
            if not path.exists():
                continue
            content = by_path.get(path.as_posix().lower())
            if content is None:
                try:
                    content = _add(db, path)
                except Exception as error:
                    log(f"Not added to rekordbox, so nothing was replaced: {path.name} ({error})")
                    continue
                by_path[path.as_posix().lower()] = content
                added += 1
            before = by_path.pop(Path(old).as_posix().lower(), None)
            if before is not None and before is not content:
                _swap(db, before, content)
            replaced.append(old)
        existing = rekordbox.playlist_paths(db)
        for name, paths in pending["playlists"].items():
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
    return added, listed, replaced


def _swap(db, old, new) -> None:
    """The new track takes the old one's place in every playlist and history, then the old one leaves
    the collection with everything rekordbox kept about it (cues, tags), as when rekordbox removes a track."""
    from pyrekordbox.db6 import tables

    moved = (tables.DjmdSongPlaylist, tables.DjmdSongHistory)
    for song in db.query(tables.DjmdSongPlaylist).filter_by(ContentID=old.ID).all():
        if db.query(tables.DjmdSongPlaylist).filter_by(PlaylistID=song.PlaylistID, ContentID=new.ID).count():
            db.remove_from_playlist(song.PlaylistID, song)  # the new one is already in this playlist
        else:
            song.ContentID = new.ID  # same row, so the same place in the playlist
    for played in db.query(tables.DjmdSongHistory).filter_by(ContentID=old.ID).all():
        played.ContentID = new.ID
    for mapper in tables.Base.registry.mappers:
        if "ContentID" in mapper.columns and mapper.class_ not in moved:
            for row in db.query(mapper.class_).filter_by(ContentID=old.ID).all():
                db.delete(row)
    db.flush()
    db.delete(old)
    db.flush()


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
    """What waits to go into rekordbox: {"playlists": {name: [files]}, "replace": [[old file, new file]]}."""
    try:
        data = json.loads(PENDING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data.get("playlists"), dict):  # written before replacing existed: playlists only
        data = {"playlists": data}
    return {"playlists": data["playlists"], "replace": data.get("replace", [])}


def _save(pending: dict) -> None:
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(pending, indent=1, ensure_ascii=False), encoding="utf-8")
