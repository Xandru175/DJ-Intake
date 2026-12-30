"""Checks that a build has every part it needs and that each one runs, without a window, an account or a library.

    "DJ Intake" --module dj_intake.check result.txt

The release workflow runs it on the finished app of each system, and nothing is released unless it passes.
The result goes in the file named, since a windowed app has nowhere to print. Exit code 0 means all passed.
"""

import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import numpy as np

from . import RUNTIME, VERSION, audio, engine, rekordbox, soulseek, system
from .app import PAGE
from .steps import Context
from .steps.beatgrid import MODEL, detect, fit

BPM, RATE, SECONDS = 174, 44100, 60


def drums(path: Path) -> None:
    """A minute of kick and snare at BPM."""
    import soundfile as sf

    out = np.zeros(RATE * SECONDS, np.float32)
    noise = np.random.default_rng(1)
    for beat in range(int(SECONDS * BPM / 60) - 1):
        at = int(beat * 60 / BPM * RATE)
        n = np.arange(6000)
        hit = (np.sin(2 * np.pi * 55 * n / RATE) if beat % 2 == 0 else 0.6 * noise.standard_normal(6000)) * np.exp(-n / 1500)
        out[at:at + 6000] += hit * (1 if beat % 4 == 0 else 0.7)
    sf.write(path, out / np.abs(out).max() * 0.9, RATE)


def beat_grid(folder: Path) -> str:
    assert MODEL.exists() or not system.PACKAGED, f"{MODEL} is missing"
    drums(folder / "drums.flac")
    ctx = Context(tracks=[], log=lambda _: None)
    grid = fit(*detect(ctx, folder / "drums.flac"), 160, 190)
    assert abs(grid["bpm"] - BPM) < 0.1, grid
    return f"{grid['bpm']} BPM"


def fingerprint(folder: Path) -> str:
    drums(folder / "drums.flac")
    found = audio.fingerprint(folder / "drums.flac")
    assert found and len(found[0]) > 100, found
    return f"{len(found[0])} items"


def soulseek_client(folder: Path) -> str:
    ran = subprocess.run([str(soulseek.EXE), "--version"], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "APP_DIR": str(folder)}, **system.quiet(False))
    assert ran.returncode == 0, ran.stderr or ran.stdout
    return ran.stdout.strip().splitlines()[-1]


def rekordbox_library(folder: Path) -> str:
    import sqlcipher3  # noqa: F401  opens rekordbox's database
    from pyrekordbox import Rekordbox6Database  # noqa: F401
    from pyrekordbox.anlz import AnlzFile  # noqa: F401

    return "installed" if rekordbox.installed() else "no rekordbox here"


def page(folder: Path) -> str:
    import webview  # noqa: F401

    assert "DJ Intake" in PAGE.read_text(encoding="utf-8")
    return f"{len(engine.Engine().state()['steps'])} steps"


def volume_workers(folder: Path) -> str:
    """The volume step measures in several processes at once: a packed app has to be able to start them."""
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(2) as pool:
        assert list(pool.map(abs, [-1, -2])) == [1, 2]
    return "ran"


def main() -> int:
    failed, lines = False, [f"DJ Intake {VERSION}, runtime {RUNTIME}, from {Path(__file__).parent}"]
    for check in (page, fingerprint, soulseek_client, rekordbox_library, volume_workers, beat_grid):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            try:
                lines.append(f"ok      {check.__name__}: {check(Path(folder))}")
            except BaseException:
                failed = True
                lines.append(f"FAILED  {check.__name__}\n{traceback.format_exc()}")
    text = "\n".join(lines) + "\n"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(text, encoding="utf-8")
    else:
        print(text)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
