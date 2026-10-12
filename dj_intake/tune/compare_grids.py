"""Compare our beatgrids against the ones already set in rekordbox, to tune the beatgrid step.

    .venv\\Scripts\\python -m dj_intake.tune.compare_grids 40

Reads a copy of the rekordbox database and the analysis files, never writes either.
"""

import json
import os
import random
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

from .. import genres, rekordbox
from ..steps import Context
from ..steps.beatgrid import detect, grid_for

CACHE = Path(tempfile.gettempdir()) / "dj_intake_beats.json"  # detected beats, so retuning the fit is instant
# Playlists whose grids are hand-set, per genre: a name containing the text, newest playlist first.
REFERENCE_PLAYLISTS = {"dnb": ["neuro"], "dubstep": ["dubstep(v1)"]}


def reference_grids(limit: int, seed: int = 1) -> list[dict]:
    """Up to `limit` hand-set grids per genre. Tracks without hotcues are skipped: not set yet."""
    from pyrekordbox import AnlzFile, Rekordbox6Database

    database = rekordbox.db_path()
    share = database.parent / "share"
    by_id = {g.id: g for g in genres.discover()}
    found = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        shutil.copy2(database, copy)
        db = Rekordbox6Database(path=str(copy))
        hotcued = {q.ContentID for q in db.get_cue().all() if q.Kind and q.Kind > 0}
        content = {c.ID: c for c in db.get_content().all()}
        playlists = sorted(db.get_playlist().all(), key=lambda p: str(p.created_at), reverse=True)
        for genre_id, names in REFERENCE_PLAYLISTS.items():
            ids = []
            for playlist in playlists:
                if any(n in (playlist.Name or "").lower().replace(" ", "") for n in names):
                    ids += [s.ContentID for s in db.get_playlist_songs(PlaylistID=playlist.ID).all()]
            ids = [i for i in dict.fromkeys(ids) if i in hotcued and i in content]
            if seed != 1:
                random.Random(seed).shuffle(ids)
            count = 0
            for content_id in ids:
                row = content[content_id]
                path = rekordbox.local_path(row.FolderPath or "", database)
                analysis = share / (row.AnalysisDataPath or "").lstrip("/")
                if not path.is_file() or not analysis.is_file():
                    continue
                anlz = AnlzFile.parse_file(analysis)
                if "PQTZ" not in anlz.tag_types:
                    continue
                beats = anlz.get_tag("PQTZ").content.entries
                tempos = {b.tempo for b in beats}
                downbeat = next((b.time / 1000 for b in beats if b.beat == 1), None)
                if len(tempos) != 1 or downbeat is None:
                    continue  # only fixed-tempo grids are a fair reference
                found.append({"path": path, "genre": by_id[genre_id], "bpm": tempos.pop() / 100, "start": downbeat})
                count += 1
                if count == limit:
                    break
        db.close()
        db.engine.dispose()
    return found


def main(limit: int, seed: int = 1) -> None:
    ctx = Context(tracks=[], log=print)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    rows = []
    for n, ref in enumerate(reference_grids(limit, seed), 1):
        try:
            if str(ref["path"]) not in cache:
                beats, downbeats = detect(ctx, ref["path"])
                cache[str(ref["path"])] = [list(beats), list(downbeats)]
                CACHE.write_text(json.dumps(cache))
            beats, downbeats = (np.array(x) for x in cache[str(ref["path"])])
            ours = grid_for(ref["path"], beats, downbeats, ref["genre"].bpm_min, ref["genre"].bpm_max)
        except Exception as error:
            print(f"{n:3} failed ({error}): {ref['path'].name}")
            continue
        period = 60 / ref["bpm"]
        bar = 4 * period
        bar_error = (ours["start"] - ref["start"] + bar / 2) % bar - bar / 2
        beat_error = (bar_error + period / 2) % period - period / 2
        rows.append({"mp3": ref["path"].suffix.lower() == ".mp3", "genre": ref["genre"].id, "bpm_ok": ours["bpm"] == ref["bpm"],
                     "beat_ms": beat_error * 1000, "bar_ok": abs(bar_error) < period / 2})
        print(f"{n:3} ours {ours['bpm']:g} BPM / {ours['start']:.3f} s, yours {ref['bpm']:g} / {ref['start']:.3f}, "
              f"off by {beat_error * 1000:+.0f} ms{'' if rows[-1]['bar_ok'] else ', wrong downbeat'}: {ref['path'].name}")
    print()
    groups = [(f"{g.name} {fmt}", [r for r in rows if r["genre"] == g.id and r["mp3"] == (fmt == "MP3")])
              for g in genres.discover() for fmt in ("MP3", "other formats")]
    for label, group in groups:
        if not group:
            continue
        errors = np.array([r["beat_ms"] for r in group])
        print(f"{label}: {len(group)} tracks, BPM right {sum(r['bpm_ok'] for r in group)}, "
              f"downbeat right {sum(r['bar_ok'] for r in group)}, median offset {np.median(errors):+.1f} ms, "
              f"within 10 ms of the median {int(np.sum(abs(errors - np.median(errors)) <= 10))}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40, int(sys.argv[2]) if len(sys.argv) > 2 else 1)
