from pathlib import Path

from . import Context, Setting, Step
from .. import library

LIBRARY_FOLDERS = r"F:\Music; F:\HouseMusic; F:\UKG"


class Duplicates(Step):
    id = "duplicates"
    title = "Skip tracks I already have"
    description = "Matches by sound against the library, keeping different mixes apart."
    order = 30
    settings = [Setting("folders", "Library folders", LIBRARY_FOLDERS)]

    def run(self, ctx: Context, values: dict) -> None:
        lib = library.shared(ctx, values["folders"])
        for track in ctx.tracks:
            if track.rejected:
                continue
            track.record = track.record or library.describe(track.path)
            same = lib.find_same(track.record)
            if same:
                ctx.log(f"Already have it as {Path(same).name}, rejected: {track.path.name}")
                track.rejected = "Duplicate"
            else:
                lib.add(track.record)  # so two downloads of one track in a batch also match
