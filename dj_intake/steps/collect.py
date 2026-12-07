import time
from pathlib import Path

from . import Context, Step, Track
from .. import paths, system

AUDIO = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".alac", ".ogg"}
SETTLE_SECONDS = 5  # skip files changed this recently, in case one is still being moved in


class Collect(Step):
    id = "collect"
    title = "Pick up finished downloads"
    description = "Takes audio files from the downloads folder that have stopped growing."
    order = 10
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        folder = paths.COMPLETE
        if not folder.is_dir():
            ctx.log(f"Downloads folder not found: {folder}. Run {system.SETUP} to create it.")
            return
        settle = SETTLE_SECONDS
        now = time.time()
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in AUDIO or not path.is_file():
                continue
            if now - path.stat().st_mtime < settle:
                ctx.log(f"Still downloading, skipped: {path.name}")
                continue
            ctx.tracks.append(Track(path))
        ctx.log(f"Picked up {len(ctx.tracks)} files")
