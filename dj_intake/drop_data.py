"""Drop-finder measurements of tracks with hand-set hotcues, sent so the finder can learn from every user.

    .venv\\Scripts\\pythonw -m dj_intake.drop_data

The app starts this in its own process at low priority each time it opens, so it never slows the
window. It reads a copy of the rekordbox library, and for each track with hotcues you set yourself
(cues the app placed carry a name, yours do not) it measures the bars on rekordbox's grid and sends
one report: the tempo, where each hand-set hotcue sits in bars, every candidate drop boundary with
its features, and the finder's own pick. No names, tags or paths. A track is measured once, and again
only if its hand-set cues change. One copy runs at a time.
"""

import hashlib
import json
import msvcrt
import tempfile
from pathlib import Path

import numpy as np

from . import rekordbox, telemetry
from .events import Bars
from .events.drop import WEIGHTS, features
from .steps.rekordbox_hotcues import KINDS, _grid

SENT = telemetry.FOLDER / "drop-data-sent.json"
LOCK = telemetry.FOLDER / "drop-data.lock"
SLOTS = "ABCDEFGH"


def main() -> None:
    if not telemetry.KEY:
        return
    telemetry.WAITING = telemetry.FOLDER / "reports-waiting-drop-data.jsonl"  # the app's process keeps its own
    telemetry.FOLDER.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK, "a")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:  # another copy is already measuring
        return
    try:
        measure()
    except Exception as error:
        telemetry.exception(error, where="drop data", wait=True)


def measure() -> None:
    try:
        database = rekordbox.db_path()
    except Exception:  # no rekordbox 6 on this PC
        return
    if not database.is_file():
        return
    from pyrekordbox import Rekordbox6Database

    sent = _sent()
    install = telemetry.install_id()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        rekordbox.copy_database(database, copy)
        db = Rekordbox6Database(path=str(copy))
        try:
            for content in db.get_content().all():
                cues = sorted((KINDS.index(q.Kind), q.InMsec / 1000) for q in content.Cues
                              if q.Kind in KINDS and not q.Comment)
                if not cues or not content.BPM:
                    continue
                key = hashlib.sha1(f"{install}|{content.ID}|{cues}".encode()).hexdigest()
                if key in sent:
                    continue
                report = _report(database, content, cues, key)
                if report:
                    telemetry.send("drop_cues", report, wait=True)
                sent.add(key)  # a track that cannot be measured is not tried again either
                _save(sent)
        finally:
            db.close()
            db.engine.dispose()


def _report(database, content, cues, key) -> dict | None:
    try:
        bpm, start = _grid(database, content)
        bars = Bars(rekordbox.local_path(content.FolderPath or "", database), bpm, start)
    except Exception:  # not analysed, a changing grid, or the file is missing
        return None
    numbers, x = features(bars)
    if not len(numbers):
        return None
    guess = int(numbers[np.argmax(x @ WEIGHTS)])
    cue_bars = {SLOTS[slot]: round((seconds - start) / bars.seconds, 2) for slot, seconds in cues}
    return {"track": key, "bpm": bpm, "bars": int(bars.count), "first_bar": int(bars.first),
            "cue_bars": cue_bars, "guess_bar": guess,
            "guess_is_a_plus_16": "A" in cue_bars and round(cue_bars["A"]) + 16 == guess,
            "boundaries": numbers.astype(int).tolist(), "features": np.round(x, 4).tolist()}


def _sent() -> set[str]:
    try:
        return set(json.loads(SENT.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _save(sent: set[str]) -> None:
    try:
        SENT.write_text(json.dumps(sorted(sent)), encoding="utf-8")
    except OSError:
        pass


if __name__ == "__main__":
    main()
