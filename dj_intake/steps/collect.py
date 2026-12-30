import time
from pathlib import Path

from . import Context, Step, Track
from .. import paths, requested, system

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
            ctx.log(f"Downloads folder not found: {folder}. {system.GET_AGAIN}")
            return
        settle = SETTLE_SECONDS
        now = time.time()
        fetched = ctx.shared.get("downloaded", {})  # this run's own downloads, which it saw finish
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() not in AUDIO or not path.is_file():
                continue
            if str(path).lower() not in fetched and now - path.stat().st_mtime < settle:
                ctx.log(f"Still downloading, skipped: {path.name}")
                continue
            ctx.tracks.append(Track(path))
        late = 0
        named = ctx.shared.setdefault("downloaded", {})
        for track, asked in requested.arrived([t.path for t in ctx.tracks]).items():
            if str(track).lower() in named:  # fetched by this run's download step
                continue
            named[str(track).lower()] = (asked["artist"], asked["title"])
            found = next(t for t in ctx.tracks if t.path == track)
            if asked["playlist"] != ctx.playlist():
                found.playlist = asked["playlist"]
                late += 1
        ctx.log(f"Picked up {len(ctx.tracks)} files"
                + (f", {late} of them late downloads for other playlists, which go in those" if late else ""))
