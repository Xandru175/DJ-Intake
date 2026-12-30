"""Puts the run's tracks straight into the rekordbox collection and the run's playlist.

The playlist is the one picked or typed under More, else one with the link's own name, else one named after the
day. An existing one is added to, a new name is made at the top level. Tracks you already have go in it too,
as the rekordbox tracks they already are. Rekordbox must be closed, since it overwrites its
database on exit: the run asks you to quit it, and if you cancel, tracks wait and go in on a later
run.

A track you chose to replace with a better copy of the same recording stays the rekordbox track it
was, now playing the new file: cues, play count, rating, colour, comments, tags, playlists and
history all stay. Its cues move by the gap between the two files, and rekordbox analyses the new
file the next time it opens the track.

A track you chose to replace with a different version is swapped: the new file becomes a new
rekordbox track, takes the old one's place in every playlist and history it was in, and the old
one leaves the collection with its cues, which would not fit.

Either way the old file moves to the Replaced folder. Nothing is deleted from disk.
The database is backed up before every write.
"""

import json
from pathlib import Path

from . import Context, Step
from .. import audio, library, rekordbox, system

PENDING = system.DATA / "rekordbox_pending.json"
EMPTY = {"playlists": {}, "replace": []}


class RekordboxLibrary(Step):
    id = "rekordbox_library"
    title = "Add to rekordbox"
    rekordbox = True
    working = "Adding to rekordbox"
    description = "Adds the tracks to the rekordbox collection and the playlist. Rekordbox must be closed."
    order = 92
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        pending = _load()
        for playlist, files in ctx.by_playlist().items():
            entries = pending["playlists"].setdefault(playlist, [])
            entries += [path for path in files if path not in entries]
        for track in ctx.tracks:
            swap = [track.replaces, str(track.path), track.carry]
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
        # Replacing comes first, so the new track is in place before the playlists fill.
        for old, new, *carry in pending["replace"]:  # the same recording: your rekordbox track, on the new file
            path = Path(new)
            before = by_path.get(Path(old).as_posix().lower())
            if (carry and carry[0] is not None and path.exists() and before is not None
                    and path.as_posix().lower() not in by_path):
                _repoint(db, before, path, carry[0])
                del by_path[Path(old).as_posix().lower()]
                by_path[path.as_posix().lower()] = before
                replaced.append(old)
        if replaced:
            db.commit()  # saved apart: a track added below cannot be saved in one go with a changed older one
        for old, new, *_ in pending["replace"]:  # a different version: a fresh track in the old one's place
            path = Path(new)
            if not path.exists() or old in replaced:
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


def _repoint(db, content, path: Path, shift: float) -> None:
    """The rekordbox track now plays the file at path. Everything set on the track stays. Its cues move by
    shift seconds, and its analysis is dropped, as on a track just added, so rekordbox analyses the new file."""
    from pyrekordbox.db6 import tables

    tags = audio.read_tags(path)
    details = audio.file_details(path)
    content.FolderPath = path.as_posix()
    content.FileNameL = path.name
    content.FileSize = path.stat().st_size
    content.FileType = getattr(tables.FileType, path.suffix.lstrip(".").upper()).value
    content.Length = round(tags["duration"])
    content.BitRate, content.SampleRate, content.BitDepth = details
    content.AnalysisDataPath = None
    content.Analysed = None
    moved = round(shift * 1000)

    def move(cue: dict) -> dict:
        """A cue's time fields, shifted. Rekordbox keeps each time in milliseconds and in 150ths of a second."""
        changed = {}
        for msec, frame in (("InMsec", "InFrame"), ("OutMsec", "OutFrame")):
            if cue.get(msec) is not None and cue[msec] >= 0:
                changed[msec] = max(0, cue[msec] + moved)
                changed[frame] = round(changed[msec] * 150 / 1000)
        return changed

    for cue in db.query(tables.DjmdCue).filter_by(ContentID=content.ID).all():
        for field, value in move({"InMsec": cue.InMsec, "OutMsec": cue.OutMsec}).items():
            setattr(cue, field, value)
        cue.InPointSeekInfo = cue.OutPointSeekInfo = None  # where the point sat inside the old file
    for copy in db.query(tables.ContentCue).filter_by(ContentID=content.ID).all():  # rekordbox's own copy of the cues
        try:
            cues = json.loads(copy.Cues or "[]")
        except ValueError:
            continue
        copy.Cues = json.dumps([{**cue, **move(cue)} for cue in cues], separators=(",", ":"), ensure_ascii=False)
    db.flush()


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


def waiting() -> bool:
    """Whether tracks from an earlier run still wait for rekordbox to be closed."""
    pending = _load()
    return bool(pending["playlists"] or pending["replace"])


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
