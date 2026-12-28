"""What the app set in rekordbox, and what you changed afterwards, so its mistakes can be found and fixed.

    .venv\\Scripts\\python -m dj_intake.made

Every gain, beat grid and hotcue the app writes is kept in made.json. You fix what sounds wrong in
rekordbox as you play. look() compares rekordbox with made.json and adds a line to your_changes.jsonl for
each thing you changed: the track, the app's value, yours, and when. It runs in the background each time
the app opens, and before every write to rekordbox, and reads a copy, so rekordbox can stay open.
Run as above, this module looks once and lists every value that differs from the app's now.
Nothing here leaves this computer.
"""

import json
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import rekordbox, system

MADE = system.DATA / "made.json"  # {kind: {key: {"app": value, "at": when written, "now": value last seen}}}
CHANGES = system.DATA / "your_changes.jsonl"  # one line per change you made, never rewritten
LOCK = system.DATA / "made.lock"
LOCK_SECONDS = 30  # how long a write waits for a look to finish

GAIN, GRID, CUE = "gain", "grid", "cue"
# keys: a gain has the rekordbox track id, a grid the file (file_key), a hotcue the file and slot (cue_key)
SAME_DB = 0.05
SAME_BPM = 0.005
SAME_MS = 3  # grids and hotcues closer than this are the same
SLOTS = "ABCDEFGH"


def file_key(path: Path) -> str:
    return path.as_posix().lower()


def cue_key(path: Path, slot: int) -> str:
    return f"{file_key(path)}|{SLOTS[slot]}"


def values(kind: str) -> dict:
    """{key: the value the app last wrote}."""
    return {key: entry["app"] for key, entry in _load()[kind].items()}


def record(kind: str, new: dict) -> None:
    """Notes values the app has just written: {key: value}. A gain is dB, a grid {'bpm', 'start'}, a hotcue ms."""
    if not new:
        return
    with _locked():
        made = _load()
        at = _now()
        made[kind].update({key: {"app": value, "at": at, "now": value} for key, value in new.items()})
        _save(made)


def look() -> list[dict]:
    """Notes every value that changed in rekordbox since the last look, and returns those changes."""
    from pyrekordbox import Rekordbox6Database  # slow import, only when needed

    database = rekordbox.db_path()
    with _locked(), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        made = _load()
        copy = Path(folder) / "master.db"
        rekordbox.copy_database(database, copy)
        db = Rekordbox6Database(path=str(copy))
        try:
            found = _compare(made, db.get_content().all(), database)
        finally:
            db.close()
            db.engine.dispose()
        if found:
            with CHANGES.open("a", encoding="utf-8") as file:
                file.writelines(json.dumps(change, ensure_ascii=False) + "\n" for change in found)
        _save(made)
    return found


def _compare(made: dict, contents, database: Path) -> list[dict]:
    from .steps.rekordbox_grids import analysis_file
    from .steps.rekordbox_hotcues import KINDS

    found = []

    def check(kind: str, key: str, now, same, content, changed) -> None:
        entry = made[kind][key]
        if same(entry["now"], now):
            return
        found.append({"seen": _now(), "changed": changed, "kind": kind, "key": key,
                      "track": f"{content.ArtistName + ' - ' if content.ArtistName else ''}{content.Title}",
                      "app": entry["app"], "before": entry["now"], "yours": now})
        entry["now"] = now

    slots = {}  # file: slots the app set
    for key in made[CUE]:
        path, slot = key.rsplit("|", 1)
        slots.setdefault(path, []).append(slot)
    for c in contents:
        if str(c.ID) in made[GAIN] and c.MixerParams:
            gain = c.MixerParams[0]
            check(GAIN, str(c.ID), gain.Gain, same_gain, c, _utc(gain.updated_at))
        path = file_key(rekordbox.local_path(c.FolderPath or "", database))
        if path in made[GRID]:
            dat = analysis_file(database, c)
            grid = _grid(dat) if dat and dat.is_file() else None
            if grid:  # none while rekordbox has not analysed a replaced file yet
                when = datetime.fromtimestamp(dat.stat().st_mtime, timezone.utc)
                check(GRID, path, grid, same_grid, c, when.isoformat(timespec="seconds"))
        if path in slots:
            cues = {SLOTS[KINDS.index(q.Kind)]: q for q in c.Cues if q.Kind in KINDS}
            for slot in slots[path]:
                cue = cues.get(slot)
                check(CUE, f"{path}|{slot}", cue.InMsec if cue else None, same_cue, c,
                      _utc(cue.updated_at) if cue else None)
    return found


def _grid(dat: Path) -> dict | None:
    """Rekordbox's grid: {'bpm', 'start'}, with 'tempos' when you gave it more than one, or None when it has none."""
    from pyrekordbox.anlz import AnlzFile

    try:
        beats = AnlzFile.parse_file(dat).get_tag("PQTZ").content.entries
    except Exception:
        return None
    start = next((b.time / 1000 for b in beats if b.beat == 1), None)
    if start is None:
        return None
    grid = {"bpm": beats[0].tempo / 100, "start": start}
    tempos = len({b.tempo for b in beats})
    return {**grid, "tempos": tempos} if tempos > 1 else grid


def same_gain(a: float, b: float) -> bool:
    return abs(a - b) < SAME_DB


def same_grid(a: dict, b: dict) -> bool:
    if abs(a["bpm"] - b["bpm"]) >= SAME_BPM or a.get("tempos") != b.get("tempos"):
        return False
    bar = 240 / b["bpm"]
    gap = (a["start"] - b["start"]) % bar
    return min(gap, bar - gap) * 1000 <= SAME_MS


def same_cue(a: int | None, b: int | None) -> bool:
    return a is b if a is None or b is None else abs(a - b) <= SAME_MS


SAME = {GAIN: same_gain, GRID: same_grid, CUE: same_cue}


def standing() -> list[dict]:
    """Your latest change to each thing the app set, leaving out what is back at the app's value."""
    made = _load()
    latest = {}
    try:
        lines = CHANGES.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for change in map(json.loads, filter(None, lines)):
        latest[change["kind"], change["key"]] = change
    return [c for (kind, key), c in latest.items()
            if key in made[kind] and not SAME[kind](made[kind][key]["app"], made[kind][key]["now"])]


def _load() -> dict:
    try:
        return json.loads(MADE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _from_older_files()


def _from_older_files() -> dict:
    """What earlier versions wrote, from the files they kept."""
    def read(name: str, empty):
        try:
            return json.loads((system.DATA / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty

    def entry(value) -> dict:
        return {"app": value, "at": None, "now": value}

    made = {GAIN: {key: entry(gain) for key, gain in read("gain_written.json", {}).items()}, GRID: {}, CUE: {}}
    intake = {file_key(Path(p)): t for p, t in read("rekordbox_tracks.json", {}).get("tracks", {}).items()}
    checked = read("grids_checked.json", {})
    for path in read("grids_written.json", []):
        grid = intake.get(path, {}).get("grid") or checked.get(path, {}).get("grid")
        if grid:
            made[GRID][path] = entry({"bpm": grid["bpm"], "start": grid["start"]})
    for path in read("cues_written.json", []):
        for cue in intake.get(path, {}).get("cues") or []:
            made[CUE][f"{path}|{SLOTS[cue['slot']]}"] = entry(round(cue["start"] * 1000))
    return made


def _save(made: dict) -> None:
    MADE.parent.mkdir(parents=True, exist_ok=True)
    part = MADE.with_suffix(".part")
    part.write_text(json.dumps(made, indent=1, ensure_ascii=False), encoding="utf-8")
    part.replace(MADE)  # whole or not at all, so a crash never leaves half a file


@contextmanager
def _locked():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a") as file:
        give_up = time.monotonic() + LOCK_SECONDS
        while not system.lock(file):
            if time.monotonic() > give_up:
                raise TimeoutError("another copy of DJ Intake is busy with made.json")
            time.sleep(0.2)
        yield


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc(when: datetime | None) -> str | None:
    if when is None:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).isoformat(timespec="seconds")


def _words(kind: str, value) -> str:
    if value is None:
        return "deleted"
    if kind == GAIN:
        return f"{value:+.1f} dB"
    if kind == CUE:
        return f"{value / 1000:.3f} s"
    tempos = f", {value['tempos']} tempos" if value.get("tempos") else ""
    return f"{value['bpm']:g} BPM from {value['start']:.3f} s{tempos}"


def main() -> None:
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"{len(look())} new changes. Everything that differs from what the app set:\n")
    print("| Track | What | The app | You | When |\n|---|---|---|---|---|")
    for c in sorted(standing(), key=lambda c: (c["kind"], c["changed"] or c["seen"])):
        what = f"cue {c['key'][-1]}" if c["kind"] == CUE else c["kind"]
        print(f"| {c['track']} | {what} | {_words(c['kind'], c['app'])} | {_words(c['kind'], c['yours'])} | "
              f"{(c['changed'] or c['seen'])[:16].replace('T', ' ')} |")


if __name__ == "__main__":
    main()
