import shutil
from pathlib import Path

from . import Context, Setting, Step


class FileIntoLibrary(Step):
    id = "file_into_library"
    title = "Move into music folder"
    description = "Moves each accepted file into the music folder, never overwriting one."
    order = 80
    settings = [Setting("folder", "Music folder", r"F:\Music")]

    def run(self, ctx: Context, values: dict) -> None:
        target = Path(values["folder"])
        target.mkdir(parents=True, exist_ok=True)
        moved = 0
        for track in ctx.tracks:
            if track.rejected:
                continue
            dest = _free_name(target / track.path.name)
            shutil.move(track.path, dest)
            track.path = dest
            moved += 1
        ctx.log(f"Moved {moved} files into {target}")


def _free_name(path: Path) -> Path:
    n = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate
