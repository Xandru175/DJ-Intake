"""Our beat grids over rekordbox's own, on intake tracks rekordbox has analysed.

Rekordbox analyses a track itself the first time it opens with it, and often lands at half
tempo. Its grid lives in the track's analysis files: ANLZ0000.DAT holds one entry per beat
(PQTZ), rebuilt here from the beatgrid step's fixed-tempo grid. ANLZ0000.EXT holds a second,
packed copy (PQT2) whose encoding is not known, so it is cleared to the empty form rekordbox
itself writes on many tracks, leaving the DAT grid in charge. The BPM column in master.db is set
to match. Tracks rekordbox has not analysed yet are done on a later run.
Each track's grid is written once: a grid you fix by hand in rekordbox afterwards stays yours.
Rekordbox must be closed.
"""

import json
from pathlib import Path

from . import Context, Step
from .. import made, rekordbox, system
from .rekordbox_xml import STATE as XML_STATE

MATCH_MS = 2  # a grid already this close to ours is left alone
DONE = system.DATA / "grids_written.json"  # tracks whose grid is settled


class RekordboxGrids(Step):
    id = "rekordbox_grids"
    title = "Grids into rekordbox"
    rekordbox = True
    working = "Setting beat grids"
    description = "Writes our beat grids over rekordbox's analysis on intake tracks. Rekordbox must be closed."
    order = 93
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        try:
            grids = {Path(p).as_posix().lower(): t["grid"]
                     for p, t in json.loads(XML_STATE.read_text(encoding="utf-8"))["tracks"].items() if t.get("grid")}
        except (OSError, ValueError, KeyError):
            return
        if not grids or not rekordbox.closed(ctx.ask):
            return

        from pyrekordbox import Rekordbox6Database  # slow import, only when needed

        database = rekordbox.db_path()
        db = Rekordbox6Database(path=str(database))
        written = waiting = 0
        settled = set(_load_done())
        try:
            todo = []
            for content in db.get_content().all():
                path = rekordbox.local_path(content.FolderPath or "", database).as_posix().lower()
                grid = grids.get(path)
                if not grid or path in settled:
                    continue
                dat = analysis_file(database, content)
                if not dat or not dat.exists():
                    waiting += 1
                    continue
                todo.append((content, grid, dat, dat.with_suffix(".EXT")))
                settled.add(path)  # from here on the grid is yours to change
            todo = [t for t in todo if not _matches(t[2], t[1])]
            if todo:
                rekordbox.backup(database)
            for content, grid, dat, ext in todo:
                beats = _beats(grid, content.Length or 0)
                _write_dat(dat, grid["bpm"], beats)
                if ext.exists():
                    _clear_ext(ext)
                content.BPM = round(grid["bpm"] * 100)
                written += 1
            if todo:
                db.commit()
            _save_done(settled)
            made.record(made.GRID, {made.file_key(rekordbox.local_path(c.FolderPath or "", database)):
                                    {"bpm": grid["bpm"], "start": grid["start"]} for c, grid, *_ in todo})
        finally:
            db.close()
            db.engine.dispose()
        if written or waiting:
            ctx.log(f"Grids: {written} written into rekordbox"
                    + (f", {waiting} not analysed by rekordbox yet (open them in rekordbox once, then Run)"
                       if waiting else ""))


def _load_done() -> list[str]:
    try:
        return json.loads(DONE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save_done(paths: set[str]) -> None:
    DONE.parent.mkdir(parents=True, exist_ok=True)
    DONE.write_text(json.dumps(sorted(paths), ensure_ascii=False), encoding="utf-8")


def analysis_file(database: Path, content) -> Path | None:
    """The track's ANLZ0000.DAT, kept under share beside master.db."""
    if not content.AnalysisDataPath:
        return None
    return database.parent / "share" / content.AnalysisDataPath.lstrip("/")


def _beats(grid: dict, length: float) -> list[tuple[int, float]]:
    """(beat in bar, time in ms) for every beat of the fixed grid that falls inside the track."""
    period = 60_000 / grid["bpm"]
    start = grid["start"] * 1000
    first = -int(start // period)  # beats before the first downbeat, back to the track start
    end = length * 1000 if length else start + period * 4000
    beats, k = [], first
    while start + k * period <= end:
        beats.append((k % 4 + 1, start + k * period))
        k += 1
    return beats


def _matches(dat: Path, grid: dict) -> bool:
    from pyrekordbox.anlz import AnlzFile

    tag = AnlzFile.parse_file(dat).get_tag("PQTZ")
    if not tag.count:
        return False
    # bar one, not just the beat: rekordbox's own grid often has every beat right and bar one a beat off
    bar = 4 * 60_000 / grid["bpm"]
    theirs = next((e.time for e in tag.content.entries if e.beat == 1), None)
    off = None if theirs is None else (theirs - grid["start"] * 1000) % bar
    return (off is not None and min(off, bar - off) <= MATCH_MS
            and tag.content.entries[0].tempo == round(grid["bpm"] * 100))


def _write_dat(path: Path, bpm: float, beats: list[tuple[int, float]]) -> None:
    from construct import Container, ListContainer
    from pyrekordbox.anlz import AnlzFile

    anlz = AnlzFile.parse_file(path)
    tag = anlz.get_tag("PQTZ")
    tag.content.entries = ListContainer(
        Container(beat=beat, tempo=round(bpm * 100), time=round(ms)) for beat, ms in beats)
    tag.content.entry_count = len(beats)
    anlz.update_len()
    anlz.save(path)


def _clear_ext(path: Path) -> None:
    from construct import Container, ListContainer
    from pyrekordbox.anlz import AnlzFile

    anlz = AnlzFile.parse_file(path)
    if "PQT2" not in anlz.keys():
        return
    tag = anlz.get_tag("PQT2")
    tag.content.bpm = ListContainer([Container(beat=0, tempo=0, time=0), Container(beat=0, tempo=0, time=0)])
    tag.content.entries = ListContainer()
    tag.content.entry_count = tag.content.u3 = tag.content.u4 = tag.content.u5 = 0
    tag.struct.len_tag = tag.struct.len_header
    anlz.update_len()
    anlz.save(path)
