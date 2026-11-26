"""Tracks you already have: the one you have is the one that goes in the playlist, unless you say otherwise.

Each one is asked about. A playlist track whose name is already in the library is asked about by the
wishlist, before anything is downloaded. A download that sounds the same as a library track under
another name is asked about in the decision window after the run.
"""

from pathlib import Path

from . import Context, Step
from .. import library

USE_MINE = "Use mine"  # the track you have goes in the playlist; nothing new is kept
REPLACE = "Replace mine"  # the new file takes its place everywhere; yours moves to the Replaced folder
KEEP_BOTH = "Keep both"  # the new file is another track beside yours
OPTIONS = (USE_MINE, REPLACE, KEEP_BOTH)
HINT = (f"{USE_MINE}: the track you have goes in the playlist. "
        f"{REPLACE}: the new file takes its place in every playlist, and yours moves to the Replaced folder. "
        f"{KEEP_BOTH}: the new file is added beside yours.")


class Duplicates(Step):
    id = "duplicates"
    title = "Check for tracks I already have"
    description = "Holds files that sound the same as a track in your rekordbox collection or music folders."
    order = 30
    optional = False
    hold_title = "Already in your library"
    hold_hint = HINT
    hold_options = OPTIONS
    reject_folder = "Duplicate"

    def decided(self, track, choice) -> None:
        if choice == USE_MINE:
            track.rejected, track.instead = self.reject_folder, track.same
            return
        track.cleared.add(self.id)
        if choice == REPLACE:
            track.replaces = track.same

    def run(self, ctx: Context, values: dict) -> None:
        lib = library.shared(ctx)
        answered = ctx.shared.get("answered", {})  # library file: what the wishlist was told to do about it
        fetched = ctx.shared.get("downloaded", {})  # file: the playlist track it was downloaded for
        for track in ctx.tracks:
            if track.skip:
                continue
            track.record = track.record or library.describe(track.path)
            if self.id not in track.cleared:
                same = lib.find_same(track.record)
                named = [lib.find_name(*name) for name in (fetched.get(str(track.path).lower()),
                                                           (track.record["artist"], track.record["title"])) if name]
                asked = next((path for path in [*named, same] if path in answered), None)
                if asked:  # already answered before the download, so not asked twice
                    if answered[asked] == REPLACE:
                        track.replaces = asked
                        ctx.log(f"Replaces {Path(asked).name}: {track.path.name}")
                elif same:
                    track.same = same
                    self.hold(track, f"same as {Path(same).name}")
                    ctx.log(f"Already have it as {Path(same).name}, held for your decision: {track.path.name}")
                    continue
            lib.add(track.record)  # so two downloads of one track in a batch also match
