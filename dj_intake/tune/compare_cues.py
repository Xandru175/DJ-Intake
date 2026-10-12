"""Compare found drops against your hotcue A (16 bars before the drop), to tune the drop event.

    .venv\\Scripts\\python -m dj_intake.tune.compare_cues 80

Uses your own rekordbox grids, so only the drop finding is tested. Reads copies, writes nothing.
"""

import pickle
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from .. import genres, rekordbox
from ..events import Bars
from ..events.drop import Drop
from .compare_grids import REFERENCE_PLAYLISTS

CACHE = Path(tempfile.gettempdir()) / "dj_intake_bars.pickle"  # per-bar measurements, so retuning is instant
CUE_A = 1  # rekordbox's number for hotcue A
CUE_BARS_BEFORE_DROP = 16


def references(limit: int) -> list[dict]:
    from pyrekordbox import AnlzFile, Rekordbox6Database

    database = rekordbox.db_path()
    share = database.parent / "share"
    by_id = {g.id: g for g in genres.discover()}
    found = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        shutil.copy2(database, copy)
        db = Rekordbox6Database(path=str(copy))
        cue_a = {q.ContentID: q.InMsec / 1000 for q in db.get_cue().all() if q.Kind == CUE_A}
        playlists = sorted(db.get_playlist().all(), key=lambda p: str(p.created_at), reverse=True)
        for genre_id, names in REFERENCE_PLAYLISTS.items():
            ids = [s.ContentID for p in playlists if any(n in (p.Name or "").lower().replace(" ", "") for n in names)
                   for s in db.get_playlist_songs(PlaylistID=p.ID).all()]
            count = 0
            for content_id in dict.fromkeys(ids):
                row = db.get_content(ID=content_id)
                if content_id not in cue_a or row is None or not row.AnalysisDataPath:
                    continue
                path = rekordbox.local_path(row.FolderPath or "", database)
                analysis = share / row.AnalysisDataPath.lstrip("/")
                if not path.is_file() or not analysis.is_file():
                    continue
                anlz = AnlzFile.parse_file(analysis)
                if "PQTZ" not in anlz.tag_types:
                    continue
                beats = anlz.get_tag("PQTZ").content.entries
                start = next((b.time / 1000 for b in beats if b.beat == 1), None)
                if start is None or len({b.tempo for b in beats}) != 1:
                    continue
                bpm = beats[0].tempo / 100
                cue_bar = round((cue_a[content_id] - start) / (240 / bpm))
                found.append({"path": path, "genre": by_id[genre_id], "bpm": bpm, "start": start,
                              "drop": cue_bar + CUE_BARS_BEFORE_DROP})
                count += 1
                if count == limit:
                    break
        db.close()
        db.engine.dispose()
    return found


def main(limit: int) -> None:
    drop = Drop()
    cache = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    misses = Counter()
    right = total = 0
    for n, ref in enumerate(references(limit), 1):
        try:
            key = (str(ref["path"]), ref["bpm"], ref["start"])
            if key not in cache:
                cache[key] = Bars(ref["path"], ref["bpm"], ref["start"])
                CACHE.write_bytes(pickle.dumps(cache))
            bars = cache[key]
            drops = drop.find(bars, ref["genre"])
        except Exception as error:
            print(f"{n:3} failed ({error}): {ref['path'].name}")
            continue
        ours = drops[0].bar if drops else None
        total += 1
        if ours == ref["drop"]:
            right += 1
        else:
            misses["none found" if ours is None else f"{ours - ref['drop']:+d} bars"] += 1
            others = [f.bar for f in drops[:4]]
            print(f"{n:3} {ref['genre'].name}: ours bar {ours}, yours bar {ref['drop']}, all found {others}: "
                  f"{ref['path'].name}")
    print(f"\nFirst drop right on {right} of {total}. Misses: {dict(misses.most_common())}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 80)
