import time
from pathlib import Path

from . import Context, Setting, Step, Track
from .. import paths

AUDIO = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".alac", ".ogg"}


class Collect(Step):
    id = "collect"
    title = "Pick up finished downloads"
    description = "Takes audio files from the downloads folder that have stopped growing."
    order = 10
    settings = [
        Setting("settle", "Unchanged for", 10, "seconds"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        folder = paths.COMPLETE
        if not folder.is_dir():
            ctx.log(f"Downloads folder not found: {folder}. Run Setup.bat to create it.")
            return
        settle = float(values["settle"])
        now = time.time()
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in AUDIO or not path.is_file():
                continue
            if now - path.stat().st_mtime < settle:
                ctx.log(f"Still downloading, skipped: {path.name}")
                continue
            ctx.tracks.append(Track(path))
        ctx.log(f"Picked up {len(ctx.tracks)} files")
