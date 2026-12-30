"""Hotcues by your rules on tracks already in rekordbox, picked by playlist.

Uses your Hotcues rules and the beat grid rekordbox already has (ANLZ0000.DAT), finds
the events in the audio and writes the cues into master.db, where rekordbox 6 keeps hotcues.
A slot that already holds a hotcue is never overwritten: that cue is skipped and listed.
Which tracks are in the playlist is never changed. Rekordbox must be closed.
"""

import json
import uuid
from pathlib import Path

from . import Context, Setting, Step
from .hotcues import DEFAULT_RULES, SLOTS, place
from .rekordbox_grids import analysis_file
from .rekordbox_xml import STATE as XML_STATE
from .. import events, made, paths, rekordbox, system

KINDS = [1, 2, 3, 5, 6, 7, 8, 9]  # rekordbox's Kind for hotcues A to H (4 was once a loop)
DONE = system.DATA / "cues_written.json"  # intake tracks whose hotcues are settled in rekordbox
FRAMES_PER_SECOND = 150  # rekordbox's InFrame unit
COLOUR_INDEX = {"Green": 22}  # rekordbox's colour table index, read from cues set in rekordbox itself


class RekordboxHotcues(Step):
    id = "rekordbox_hotcues"
    title = "Hotcues on a rekordbox playlist"
    description = ("Places hotcues by your Hotcues rules on tracks already in rekordbox, using "
                   "rekordbox's own grids. Never overwrites a hotcue. Rekordbox must be closed.")
    order = 95
    standalone = True
    rekordbox = True
    working = "Placing hotcues"
    settings = [Setting("playlist", "Playlist", "", kind="playlist")]

    def check(self, values: dict) -> str:
        return "" if values.get("playlist", "").strip() else "Pick a playlist."

    def run(self, ctx: Context, values: dict) -> None:
        name = values["playlist"].strip()
        rules = _rules()
        if not rules:
            ctx.log("No hotcue rules: add some under More.")
            return
        if not rekordbox.closed(ctx.ask):
            ctx.log("Rekordbox stayed open, so nothing was written.")
            return

        from pyrekordbox import Rekordbox6Database  # slow import, only when needed

        database = rekordbox.db_path()
        db = Rekordbox6Database(path=str(database))
        try:
            playlist = rekordbox.playlist_paths(db).get(name)
            if playlist is None:
                ctx.log(f"No rekordbox playlist called {name}.")
                return
            planned, skipped = plan(db, database, playlist, rules, ctx.genre, ctx.each)
            if planned:
                rekordbox.backup(database)
                for content, cues in planned:
                    for cue in cues:
                        _write(db, content, cue)
                db.commit()
                _record(planned, database)
        finally:
            db.close()
            db.engine.dispose()
        report(ctx.log, name, planned, skipped)


class IntakeHotcues(Step):
    """The intake's own hotcues, onto its tracks in rekordbox. The hotcue step works them out on the
    intake's grid, and the tracks go straight into rekordbox's collection, so they are written here.
    A track is settled once rekordbox has analysed it with its cues in place: until then every run
    puts back a cue that is missing, and after that a cue you delete stays deleted."""
    id = "intake_hotcues"
    title = "Hotcues into rekordbox"
    rekordbox = True
    working = "Placing hotcues"
    description = ("Writes the intake's hotcues onto its tracks in rekordbox. Never overwrites a hotcue. "
                   "Rekordbox must be closed.")
    order = 94  # after the tracks and our grids are in rekordbox, before the gain reads hotcue A
    optional = False
    needs = "hotcue"

    def run(self, ctx: Context, values: dict) -> None:
        settled = set(_load_done())
        try:
            tracks = json.loads(XML_STATE.read_text(encoding="utf-8"))["tracks"]
        except (OSError, ValueError, KeyError):
            return
        wanted = {Path(p).as_posix().lower(): t["cues"] for p, t in tracks.items() if t.get("cues")}
        wanted = {p: cues for p, cues in wanted.items() if p not in settled}
        if not wanted or not rekordbox.closed(ctx.ask):
            return

        from pyrekordbox import Rekordbox6Database  # slow import, only when needed

        database = rekordbox.db_path()
        db = Rekordbox6Database(path=str(database))
        try:
            todo = []
            for content in db.get_content().all():
                path = rekordbox.local_path(content.FolderPath or "", database).as_posix().lower()
                taken = {KINDS.index(c.Kind) for c in content.Cues if c.Kind in KINDS}
                cues = [c for c in wanted.get(path, []) if c["slot"] not in taken]
                if cues:
                    todo.append((content, cues))
                dat = analysis_file(database, content)
                if path in wanted and dat and dat.is_file():
                    settled.add(path)
            if todo:
                rekordbox.backup(database)
                for content, cues in todo:
                    for cue in cues:
                        _write(db, content, {"colour_name": "", **cue})
                db.commit()
                _record(todo, database)
            _save_done(settled)
        finally:
            db.close()
            db.engine.dispose()
        if todo:
            ctx.log(f"Hotcues: written on {len(todo)} tracks in rekordbox")


def _load_done() -> list[str]:
    try:
        return json.loads(DONE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_done(done: set[str]) -> None:
    DONE.parent.mkdir(parents=True, exist_ok=True)
    DONE.write_text(json.dumps(sorted(done), ensure_ascii=False), encoding="utf-8")


def _rules() -> list[dict]:
    try:
        saved = json.loads(paths.SETTINGS.read_text(encoding="utf-8")).get("hotcue", {}).get("rules")
    except (OSError, ValueError):
        saved = None
    return json.loads(saved) if saved else DEFAULT_RULES


def plan(db, database, playlist, rules: list[dict], genre, each=iter) -> tuple[list, list[tuple[str, str]]]:
    """(track, cues to write) for each track in the playlist that gets a cue, and (track, why not) for the rest."""
    known = {e.id: e for e in events.discover()}
    songs = sorted(db.get_playlist_songs(PlaylistID=playlist.ID).all(), key=lambda s: s.TrackNo or 0)
    placed = made.values(made.CUE)
    planned, skipped = [], []
    for song in each(songs):
        content = song.Content
        label = f"{content.Artist.Name + ' - ' if content.Artist else ''}{content.Title}"
        taken = {KINDS.index(c.Kind) for c in content.Cues if c.Kind in KINDS}
        try:
            grid = _grid(database, content)
            path = rekordbox.local_path(content.FolderPath or "", database)
            # a hotcue of ours that is gone is one you deleted: it stays deleted
            taken |= {slot for slot in range(len(KINDS)) if made.cue_key(path, slot) in placed}
            if not path.is_file():
                raise ValueError("file not found")
            cues, missing = place(events.Bars(path, grid[0], grid[1]), rules, genre, known, taken)
        except Exception as error:
            skipped.append((label, str(error)))
            continue
        if cues:
            planned.append((content, cues))
        else:
            skipped.append((label, ", ".join(missing) or "no rule placed a cue"))
    return planned, skipped


def _grid(database, content) -> tuple[float, float]:
    """(bpm, first downbeat in seconds) from rekordbox's own grid."""
    from pyrekordbox import AnlzFile

    dat = analysis_file(database, content)
    if not dat or not dat.is_file():
        raise ValueError("not analysed by rekordbox yet")
    beats = AnlzFile.parse_file(dat).get_tag("PQTZ").content.entries
    start = next((b.time / 1000 for b in beats if b.beat == 1), None)
    if start is None:
        raise ValueError("no beat grid")
    if len({b.tempo for b in beats}) != 1:
        raise ValueError("grid changes tempo")
    return beats[0].tempo / 100, start


def _record(written: list[tuple], database: Path) -> None:
    made.record(made.CUE, {
        made.cue_key(rekordbox.local_path(content.FolderPath or "", database), cue["slot"]): round(cue["start"] * 1000)
        for content, cues in written for cue in cues})


def _write(db, content, cue: dict) -> None:
    from pyrekordbox.db6 import tables

    ms = round(cue["start"] * 1000)
    index = COLOUR_INDEX.get(cue["colour_name"])
    db.add(tables.DjmdCue.create(
        ID=str(db.generate_unused_id(tables.DjmdCue, is_28_bit=False)), UUID=str(uuid.uuid4()),
        ContentID=content.ID, ContentUUID=content.UUID, Kind=KINDS[cue["slot"]],
        InMsec=ms, InFrame=ms * FRAMES_PER_SECOND // 1000, InMpegFrame=0, InMpegAbs=0,
        OutMsec=-1, OutFrame=0, OutMpegFrame=0, OutMpegAbs=0,
        Color=255 if index is not None else -1, ColorTableIndex=index,  # -1: rekordbox's default colour
        ActiveLoop=0, Comment=cue["name"], BeatLoopSize=0, CueMicrosec=0))


def report(log, name: str, planned: list, skipped: list[tuple[str, str]]) -> None:
    log(f"Hotcues on {name}: {len(planned)} tracks got a cue, {len(skipped)} skipped.")
    for label, why in skipped:
        log(f"  Skipped ({why}): {label}")
