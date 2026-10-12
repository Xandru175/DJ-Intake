import shutil
from pathlib import Path

from . import Context, Setting, Step


class FileIntoLibrary(Step):
    id = "file_into_library"
    title = "Move into music folder"
    description = "Accepted files go to the music folder, rejected ones to a folder per reason. Nothing is overwritten."
    order = 80
    settings = [
        Setting("folder", "Music folder", r"F:\Music"),
        Setting("rejects", "Reject folder", r"F:\Soulseek\Rejected"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        music, rejects = Path(values["folder"]), Path(values["rejects"])
        library = ctx.shared.get("library")
        moved = rejected = 0
        for track in ctx.tracks:
            if track.held:
                continue
            target = rejects / track.rejected if track.rejected else music
            target.mkdir(parents=True, exist_ok=True)
            dest = _free_name(target / track.path.name)
            shutil.move(track.path, dest)
            if library and not track.rejected:
                library.moved(track.path, dest)
            track.path = dest
            if track.rejected:
                rejected += 1
            else:
                moved += 1
        ctx.log(f"Moved {moved} files into {music}, {rejected} into {rejects}")


def _free_name(path: Path) -> Path:
    n = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate
