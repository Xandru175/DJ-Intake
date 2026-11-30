"""Retrain the drop finder's weights from your hand-set hotcue A (16 bars before the drop).

    .venv\\Scripts\\python -m dj_intake.tune.train_drop

Uses every DnB-tempo track whose hotcue A you set yourself (cues the app placed carry a name, yours
do not), on your own rekordbox grids. Reads copies, writes nothing: paste the printed weights into
WEIGHTS in events/drop.py. Half the tracks are held back to report how well it does on unseen ones.
"""

import pickle
import random
import tempfile
from pathlib import Path

import numpy as np

from .. import rekordbox
from ..events import Bars
from ..events.drop import features
from ..steps.rekordbox_hotcues import _grid

CACHE = Path(tempfile.gettempdir()) / "dj_intake_drop_bars.pickle"
CUE_A = 1
CUE_BARS_BEFORE_DROP = 16
BPM_RANGE = (160, 190)


def references() -> list[tuple[Bars, int]]:
    from pyrekordbox import Rekordbox6Database

    cache = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    database = rekordbox.db_path()
    out = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / "master.db"
        rekordbox.copy_database(database, copy)
        db = Rekordbox6Database(path=str(copy))
        try:
            for c in db.get_content().all():
                a = [q for q in c.Cues if q.Kind == CUE_A and not q.Comment]
                if not a or not c.BPM or not BPM_RANGE[0] <= c.BPM / 100 <= BPM_RANGE[1]:
                    continue
                try:
                    bpm, start = _grid(database, c)
                    path = rekordbox.local_path(c.FolderPath or "", database)
                    key = (str(path), bpm, start)
                    if key not in cache:
                        cache[key] = Bars(path, bpm, start)
                except Exception:
                    continue
                bars = cache[key]
                out.append((bars, round((a[0].InMsec / 1000 - start) / bars.seconds) + CUE_BARS_BEFORE_DROP))
        finally:
            db.close()
            db.engine.dispose()
    CACHE.write_bytes(pickle.dumps(cache))
    return out


def fit(data, steps=3000, rate=0.5, shrink=1e-3) -> np.ndarray:
    """Softmax over each track's boundaries, pushed towards the one you cued."""
    w = np.zeros(data[0][1].shape[1])
    for _ in range(steps):
        grad = np.zeros_like(w)
        for _, x, k in data:
            s = x @ w
            p = np.exp(s - s.max())
            p /= p.sum()
            grad += x.T @ p - x[k]
        w -= rate * (grad / len(data) + shrink * w)
    return w


def exact(w, data) -> float:
    return float(np.mean([np.argmax(x @ w) == k for _, x, k in data]))


def main() -> None:
    data = []
    for bars, drop in references():
        numbers, x = features(bars)
        if len(numbers) and drop in numbers:
            data.append((numbers, x, int(np.where(numbers == drop)[0][0])))
    random.seed(2)
    random.shuffle(data)
    half = len(data) // 2
    print(f"{len(data)} hand-set tracks. Held-back exact: {exact(fit(data[:half]), data[half:]):.0%}")
    w = fit(data)
    print(f"Exact on all: {exact(w, data):.0%}\nWEIGHTS = {np.round(w, 3).tolist()}")


if __name__ == "__main__":
    main()
