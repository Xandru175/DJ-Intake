from pathlib import Path

from . import Context, Step
from .. import library

LIBRARY_FOLDERS = r"F:\Music"  # separate several with ;


class Duplicates(Step):
    id = "duplicates"
    title = "Check for tracks I already have"
    description = "Holds files that sound the same as a library track, so you decide after the run."
    order = 30
    optional = False
    hold_title = "Already in your library"
    reject_folder = "Duplicate"

    def run(self, ctx: Context, values: dict) -> None:
        lib = library.shared(ctx, LIBRARY_FOLDERS)
        for track in ctx.tracks:
            if track.skip:
                continue
            track.record = track.record or library.describe(track.path)
            same = lib.find_same(track.record)
            if same and self.hold(track, f"same as {Path(same).name}"):
                ctx.log(f"Already have it as {Path(same).name}, held for your decision: {track.path.name}")
            else:
                lib.add(track.record)  # so two downloads of one track in a batch also match
