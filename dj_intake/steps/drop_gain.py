"""Drop-matched gain on tracks in rekordbox: the intake's own tracks, or as a job of its own on a
playlist or the whole collection.

Sets each track's rekordbox gain (master.db, djmdMixerParam) so its drop plays at your by-ear level,
by the rule in dj_intake/loudness.py. A gain you set by hand is never changed: one changed after
rekordbox analysed the track, unless this app wrote it and it is still what the app wrote.
Tracks rekordbox has not analysed have no gain yet and are skipped: the intake step runs after you
have imported the XML, so it picks up tracks from earlier runs. Rekordbox must be closed.
The database is backed up before every write.
"""

import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import Context, Setting, Step
from .rekordbox_hotcues import _grid
from .rekordbox_xml import STATE as XML_STATE
from .. import loudness, rekordbox, system

APP = system.DATA
WRITTEN = APP / "gain_written.json"  # {rekordbox track id: gain this app last wrote}
UNDO = APP / "gain_before_drop_gain.json"  # the gains the last run replaced
BY_EAR = APP / "gain_by_ear.json"  # {rekordbox track id: the gain you set by hand that this app replaced}
TRIMMED = APP / "trim_adjusted.json"  # tracks whose gain the old flat trim step changed: not set by hand
HAND_SECONDS = 60  # a gain changed this long after rekordbox analysed the track was changed by hand
SAME_DB = 0.05
CUE_A = 1  # rekordbox's Kind for hotcue A
WORKERS = max(1, min(6, (os.cpu_count() or 2) // 3))  # leaves most of the CPU free


class DropGain(Step):
    id = "drop_gain"
    title = "Drop-matched gain"
    description = ("Sets rekordbox's gain so each track's drop plays at your level. Never changes a gain "
                   "you set by hand. Rekordbox must be closed.")
    order = 96
    standalone = True
    question = "Which tracks get drop-matched gain?"
    settings = [Setting("whole", "Whole collection", "1", kind="tick"),
                Setting("playlist", "Or this playlist", "", kind="playlist")]

    def check(self, values: dict) -> str:
        return "" if values.get("whole") == "1" or values.get("playlist", "").strip() else "Pick a playlist."

    def run(self, ctx: Context, values: dict) -> None:
        def pick(db, database):
            if values.get("whole") == "1":
                return db.get_content().all(), "the collection"
            name = values["playlist"].strip()
            playlist = rekordbox.playlist_paths(db).get(name)
            if playlist is None:
                ctx.log(f"No rekordbox playlist called {name}.")
                return [], name
            return [s.Content for s in db.get_playlist_songs(PlaylistID=playlist.ID).all()], name

        apply(ctx, pick)


class IntakeGain(Step):
    id = "intake_gain"
    title = "Drop-matched gain"
    description = ("Sets rekordbox's gain on intake tracks so each drop plays at your level, once rekordbox "
                   "has imported and analysed them. Never changes a gain you set by hand. Rekordbox must be closed.")
    order = 95
    question = "Set drop-matched gain on the new tracks?"

    def run(self, ctx: Context, values: dict) -> None:
        def pick(db, database):
            # every track the intake has put in a playlist, tracks you already had included
            wanted = {Path(p).as_posix() for p in _load(XML_STATE, {"tracks": {}})["tracks"]}
            contents = [c for c in db.get_content().all()
                        if rekordbox.local_path(c.FolderPath or "", database).as_posix() in wanted]
            if len(contents) < len(wanted):
                ctx.log(f"Gain: {len(wanted) - len(contents)} intake tracks are not imported into rekordbox yet. "
                        "They get their gain on the next run.")
            return contents, "intake tracks"

        apply(ctx, pick)


def apply(ctx: Context, pick) -> None:
    """Plans and writes the gain for the tracks pick(db, database) returns, with their name for the log."""
    if not rekordbox.closed(ctx.ask):
        ctx.log("Rekordbox stayed open, so no gain was set. It is set on the next run.")
        return
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = rekordbox.db_path()
    db = Rekordbox6Database(path=str(database))
    try:
        contents, name = pick(db, database)
        if not contents:
            return
        planned, counts = plan(contents, database, ctx.log)
        if planned:
            rekordbox.backup(database)
            write(planned)
            db.commit()
    finally:
        db.close()
        db.engine.dispose()
    ctx.log(f"Gain on {name}: " + ", ".join(f"{n} {what}" for what, n in counts.items() if n))


def plan(contents, database: Path, log, hand: bool = False) -> tuple[list[tuple[object, float]], dict[str, int]]:
    """(track, new gain) for every track whose gain should change, and how many tracks went which way.
    hand: gains set by hand are matched too, and write() keeps each one it replaces in BY_EAR."""
    written = _load(WRITTEN, {})
    trimmed = {Path(p).as_posix() for p in _load(TRIMMED, [])}
    counts = dict.fromkeys(["changed", "already right", "set by hand, left", "not analysed", "failed"], 0)
    jobs = []
    by_ear = set()
    for c in contents:
        if not c.MixerParams:
            counts["not analysed"] += 1
            continue
        path = rekordbox.local_path(c.FolderPath or "", database)
        if by_hand(c, written, trimmed, path):
            if not hand:
                counts["set by hand, left"] += 1
                continue
            by_ear.add(str(c.ID))
        bpm, cue = tempo(database, c), cue_a(c)
        if not path.is_file() or not bpm:
            counts["failed"] += 1
            continue
        jobs.append((c, path, bpm, cue))
    cache = loudness.load_cache()
    keys = [loudness.key(path, bpm, cue) for _, path, bpm, cue in jobs]
    missing = [(k, path, bpm, cue) for k, (_, path, bpm, cue) in zip(keys, jobs) if k not in cache]
    if missing:
        log(f"Gain: measuring {len(missing)} tracks")
        with ProcessPoolExecutor(WORKERS) as pool:
            for n, (k, m) in enumerate(pool.map(_measure, missing, chunksize=4), 1):
                if m is not None:
                    cache[k] = m
                if n % 100 == 0:
                    log(f"Gain: {n} of {len(missing)} measured")
        loudness.save_cache(cache)
    planned = []
    for (c, *_), k in zip(jobs, keys):
        if k not in cache:
            counts["failed"] += 1
            continue
        new = round(loudness.gain(cache[k])[0], 2)
        if abs(c.MixerParams[0].Gain - new) < SAME_DB and str(c.ID) not in by_ear:
            counts["already right"] += 1
        else:  # a by-ear gain that already matches is still written, so it counts as the app's from here on
            planned.append((c, new))
            counts["changed"] += 1
    return planned, counts


def tempo(database: Path, content) -> float:
    """BPM from rekordbox's own grid, or its BPM field when the grid cannot be read."""
    try:
        return _grid(database, content)[0]
    except Exception:
        return (content.BPM or 0) / 100


def cue_a(content) -> float | None:
    return next((q.InMsec / 1000 for q in content.Cues if q.Kind == CUE_A), None)


def by_hand(content, written: dict, trimmed: set[str], path: Path) -> bool:
    gain = content.MixerParams[0]
    mine = written.get(str(content.ID))
    if mine is not None:
        return abs(gain.Gain - mine) >= SAME_DB
    if path.as_posix() in trimmed:
        return False
    return (gain.updated_at - gain.created_at).total_seconds() > HAND_SECONDS


def write(planned: list[tuple[object, float]]) -> None:
    """Sets the gains (commit the session after) and records them, with the old ones for undo."""
    written = _load(WRITTEN, {})
    trimmed = {Path(p).as_posix() for p in _load(TRIMMED, [])}
    by_ear = _load(BY_EAR, {})
    database = rekordbox.db_path()
    undo = {}
    for c, new in planned:
        undo[str(c.ID)] = [p.Gain for p in c.MixerParams]
        if by_hand(c, written, trimmed, rekordbox.local_path(c.FolderPath or "", database)):
            by_ear[str(c.ID)] = c.MixerParams[0].Gain  # the latest gain set by ear, kept for good
        for p in c.MixerParams:
            p.Gain = new
        written[str(c.ID)] = new
    _save(UNDO, undo)
    _save(BY_EAR, by_ear)
    _save(WRITTEN, written)


def _measure(job) -> tuple[str, dict | None]:
    k, path, bpm, cue = job
    try:
        return k, loudness.measure(path, bpm, cue)
    except Exception:
        return k, None


def _load(path: Path, empty):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def _save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
