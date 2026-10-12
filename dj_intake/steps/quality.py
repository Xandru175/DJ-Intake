from . import Context, Setting, Step
from .. import audio


class Quality(Step):
    id = "quality"
    title = "Reject fake 320s"
    description = "Rejects files whose high frequencies stop early, meaning they were re-encoded from low quality."
    order = 20
    settings = [Setting("cutoff", "Lowest real cutoff", 19.0, "kHz")]

    def run(self, ctx: Context, values: dict) -> None:
        lowest = float(values["cutoff"])
        for track in ctx.tracks:
            if track.rejected:
                continue
            cutoff = audio.cutoff_khz(track.path)
            if cutoff is None:
                ctx.log(f"Could not read, rejected: {track.path.name}")
                track.rejected = "Unreadable"
            elif cutoff < lowest:
                ctx.log(f"Stops at {cutoff} kHz, rejected: {track.path.name}")
                track.rejected = "Low quality"
