"""Finds tracks in rekordbox whose beat grid is off and puts our grid in its place, as a job of its own
on a playlist or the whole collection.

Each track's grid is checked against the one the beatgrid step works out from the audio. A grid is off
when its tempo differs (rekordbox often lands at half tempo), its beats sit more than OFF_MS from ours,
or bar one is a beat out. Off grids get ours, written the way the intake's grids are (rekordbox_grids).
Left alone: a grid with more than one tempo (set by hand), a track where our own grid is unsure, and a
half or double tempo on a track outside the genre's BPM range, where either could be right.
Each track is written once: a grid you fix afterwards stays yours.

The check reads a copy of the database, so rekordbox can stay open while it runs; what it found is
kept, so a stopped run carries on where it was. Rekordbox must be closed to write. The database and
every analysis file that changes are backed up first.
"""

import json
import shutil
import tempfile
import time
from pathlib import Path

from . import Context, Setting, Step
from .beatgrid import ANY_GENRE_BPM, FIT_AT_LEAST, detect, grid_for
from .rekordbox_grids import _beats, _clear_ext, _load_done, _save_done, _write_dat, analysis_file
from .. import made, rekordbox, system

OFF_MS = 15  # beats further than this from ours are off; closer is the gap between two good grids
CHECKED = system.DATA / "grids_checked.json"  # {file: {"stamp": size and time, "grid": our grid or None}}
SAVE_EVERY = 20  # tracks checked between saves of CHECKED
NUDGE_FIT = 0.7  # how well beats must fit our grid (0 to 1) to change a tempo by a hair, such as 174 to 173.9


class FixGrids(Step):
    id = "fix_grids"
    title = "Fix off grids"
    description = ("Checks the beat grids rekordbox has against the audio and fixes the ones that are off: "
                   "half tempo, beats out of time, or bar one a beat out. Leaves grids you set by hand. "
                   "Rekordbox can stay open while it checks, and must be closed to write.")
    order = 97
    standalone = True
    rekordbox = True
    working = "Checking beat grids"
    settings = [Setting("whole", "Whole collection", "1", kind="tick"),
                Setting("playlist", "Or this playlist", "", kind="playlist")]

    def check(self, values: dict) -> str:
        return "" if values.get("whole") == "1" or values.get("playlist", "").strip() else "Pick a playlist."

    def run(self, ctx: Context, values: dict) -> None:
        tracks, name = collect(values, ctx.log)
        if not tracks:
            return
        fixes, counts = plan(ctx, tracks)
        if fixes:
            if not rekordbox.closed(ctx.ask):
                ctx.log("Rekordbox stayed open, so no grid was written. The checks are kept: "
                        "the next run writes them straight away.")
                return
            counts["fixed"] = write(fixes, ctx.log)
            counts["to fix"] = 0
        ctx.log(f"Grids on {name}: " + ", ".join(f"{n} {what}" for what, n in counts.items() if n))


def collect(values: dict, log) -> tuple[list[dict], str]:
    """The tracks to check, read from a copy of the database, with the name for the log."""
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = rekordbox.db_path()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        rekordbox.copy_database(database, copy)
        db = Rekordbox6Database(path=str(copy))
        try:
            if values.get("whole") == "1":
                contents, name = db.get_content().all(), "the collection"
            else:
                name = values["playlist"].strip()
                playlist = rekordbox.playlist_paths(db).get(name)
                if playlist is None:
                    log(f"No rekordbox playlist called {name}.")
                    return [], name
                contents = [s.Content for s in db.get_playlist_songs(PlaylistID=playlist.ID).all()]
            tracks = [{"id": str(c.ID), "path": rekordbox.local_path(c.FolderPath or "", database),
                       "dat": analysis_file(database, c)} for c in contents if c is not None]
        finally:
            db.close()
            db.engine.dispose()
    return tracks, name


def plan(ctx: Context, tracks: list[dict]) -> tuple[list[tuple], dict[str, int]]:
    """(track, file key, rekordbox's grid, our grid, why it is off) for every grid to fix, and the counts."""
    counts = dict.fromkeys(["fixed", "to fix", "already right", "set by hand, left", "unsure, left",
                            "fixed before", "not analysed", "failed"], 0)
    settled = set(_load_done())
    checked = _load()
    todo = []
    for t in tracks:
        key = t["path"].as_posix().lower()
        if key in settled:
            counts["fixed before"] += 1
            continue
        if not t["dat"] or not t["dat"].exists():
            counts["not analysed"] += 1
            continue
        if not t["path"].is_file():
            counts["failed"] += 1
            continue
        try:
            theirs = their_grid(t["dat"])
        except Exception:
            counts["failed"] += 1
            continue
        if theirs is None:
            counts["not analysed"] += 1
        elif theirs == "hand":
            counts["set by hand, left"] += 1
        else:
            todo.append((t, key, theirs))

    fresh = [k for t, k, _ in todo if checked.get(k, {}).get("stamp") != _stamp(t["path"])]
    if fresh:
        ctx.log(f"Grids: checking {len(fresh)} tracks against the audio")
        ctx.progress(0, len(fresh))
    fixes, done = [], 0
    for t, key, theirs in todo:
        stamp = _stamp(t["path"])
        if checked.get(key, {}).get("stamp") != stamp:
            try:
                ours = our_grid(ctx, t["path"])
            except Exception:
                ours = None
            checked[key] = {"stamp": stamp, "grid": ours}
            done += 1
            ctx.progress(done, len(fresh))
            if done % SAVE_EVERY == 0:
                _save(checked)
        ours = checked[key]["grid"]
        if ours is None:
            counts["failed"] += 1
            continue
        if not sure(theirs, ours):
            counts["unsure, left"] += 1
            continue
        reason = off(theirs, ours)
        if reason is None:
            counts["already right"] += 1
        else:
            fixes.append((t, key, theirs, ours, reason))
            counts["to fix"] += 1
    _save(checked)
    return fixes, counts


def their_grid(dat: Path) -> dict | str | None:
    """Rekordbox's grid as {'bpm', 'start'}, "hand" when it has more than one tempo, None when it has none."""
    from pyrekordbox.anlz import AnlzFile

    anlz = AnlzFile.parse_file(dat)
    if "PQTZ" not in anlz.tag_types:
        return None
    beats = anlz.get_tag("PQTZ").content.entries
    downbeat = next((b.time / 1000 for b in beats if b.beat == 1), None)
    if not beats or downbeat is None:
        return None
    tempos = {b.tempo for b in beats}
    if len(tempos) != 1:
        return "hand"
    return {"bpm": tempos.pop() / 100, "start": downbeat}


def our_grid(ctx: Context, path: Path) -> dict:
    """Our grid inside the genre's BPM range, or anywhere in ANY_GENRE_BPM when the genre's does not fit.
    'in_genre' says which."""
    beats, downbeats = detect(ctx, path)
    if ctx.genre is not None:
        grid = grid_for(path, beats, downbeats, ctx.genre.bpm_min, ctx.genre.bpm_max)
        if grid["fit"] >= FIT_AT_LEAST:
            return {**grid, "in_genre": True}
    return {**grid_for(path, beats, downbeats, *ANY_GENRE_BPM), "in_genre": False}


def sure(theirs: dict, ours: dict) -> bool:
    """Our grid is fit to replace theirs. Outside the genre's range, half or double tempo is a matter of taste."""
    if ours["fit"] < FIT_AT_LEAST:
        return False
    ratio = ours["bpm"] / theirs["bpm"]
    if abs(ratio - 1) < 0.02 and ours["fit"] < NUDGE_FIT:
        return False
    return ours["in_genre"] or not (abs(ratio - 2) < 0.02 or abs(ratio - 0.5) < 0.005)


def off(theirs: dict, ours: dict) -> str | None:
    """Why rekordbox's grid is off against ours, in plain words, or None when it is right."""
    if abs(theirs["bpm"] - ours["bpm"]) >= 0.005:
        return f"{theirs['bpm']:g} BPM, should be {ours['bpm']:g}"
    period = 60 / ours["bpm"]
    bar = 4 * period
    bar_error = (ours["start"] - theirs["start"] + bar / 2) % bar - bar / 2
    beat_error = (bar_error + period / 2) % period - period / 2
    if abs(beat_error) * 1000 > OFF_MS:
        return f"beats {abs(beat_error) * 1000:.0f} ms {'early' if beat_error > 0 else 'late'}"
    if abs(bar_error) >= period / 2:
        return "bar one a beat out"
    return None


def write(fixes: list[tuple], log) -> int:
    """Writes our grids over the off ones and returns how many. A grid that changed since the check
    (you fixed it in rekordbox meanwhile) is left alone."""
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = rekordbox.db_path()
    keep = rekordbox.BACKUPS / f"grids-{time.strftime('%Y%m%d-%H%M%S')}"
    db = Rekordbox6Database(path=str(database))
    settled = set(_load_done())
    written = {}
    try:
        contents = {str(c.ID): c for c in db.get_content().all()}
        rekordbox.backup(database)
        for t, key, theirs, ours, reason in fixes:
            content = contents.get(t["id"])
            dat = analysis_file(database, content) if content else None
            if not dat or not dat.exists() or their_grid(dat) != theirs:
                continue
            ext = dat.with_suffix(".EXT")
            _keep(keep, database, dat, ext)
            _write_dat(dat, ours["bpm"], _beats(ours, content.Length or 0))
            if ext.exists():
                _clear_ext(ext)
            content.BPM = round(ours["bpm"] * 100)
            settled.add(key)
            written[key] = {"bpm": ours["bpm"], "start": ours["start"]}
            log(f"Grid fixed ({reason}): {t['path'].name}")
        if written:
            db.commit()
            _save_done(settled)
            made.record(made.GRID, written)
    finally:
        db.close()
        db.engine.dispose()
    if written:
        log(f"The old analysis files are in {keep}")
    return len(written)


def _keep(folder: Path, database: Path, *files: Path) -> None:
    share = database.parent / "share"
    for f in files:
        if f.exists():
            target = folder / f.relative_to(share)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)


def _stamp(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return ""
    return f"{st.st_size}:{int(st.st_mtime)}"


def _load() -> dict:
    try:
        return json.loads(CHECKED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    CHECKED.parent.mkdir(parents=True, exist_ok=True)
    CHECKED.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
