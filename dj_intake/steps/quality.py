from . import Context, Step
from .. import audio

LOWEST_CUTOFF_KHZ = 19.0  # a real 320 kbps MP3 or lossless file has content up to 19.5 kHz or higher


class Quality(Step):
    id = "quality"
    title = "Check for fake 320s"
    description = "Holds files whose high frequencies stop early, so you decide after the run."
    order = 20
    optional = False
    working = "Checking the quality"
    hold_title = "These may sound worse than they claim"
    reject_folder = "Low quality"

    def run(self, ctx: Context, values: dict) -> None:
        for track in ctx.each(ctx.tracks):
            if track.skip:
                continue
            cutoff = audio.cutoff_khz(track.path)
            if cutoff is None:
                ctx.log(f"Could not check quality, kept: {track.path.name}")
            elif cutoff < LOWEST_CUTOFF_KHZ and self.hold(track, f"stops at {cutoff} kHz"):
                ctx.log(f"Stops at {cutoff} kHz, held for your decision: {track.path.name}")
