import shutil
from pathlib import Path

from . import GENRE_PAGE, Context, Setting, Step
from .. import paths


class FileIntoLibrary(Step):
    id = "file_into_library"
    title = "Move into music folder"
    description = ("Accepted files go to the genre's music folder, rejected ones to a folder per reason. "
                   "Nothing is overwritten or deleted: a file you replace moves to the Replaced folder.")
    order = 80
    question = "Move the files into the music folder?"
    settings = [Setting("folder", "Music folder", "", kind="folder", per_genre=True, page=GENRE_PAGE)]

    def check(self, values: dict) -> str:
        folder = values["folder"].strip()
        if not folder:
            return "Pick a music folder for this genre"
        if not Path(folder).is_dir():
            return f"Music folder not found: {folder}"
        return ""

    def run(self, ctx: Context, values: dict) -> None:
        music, rejects = Path(values["folder"]), paths.REJECTED
        library = ctx.shared.get("library")
        moved = rejected = 0
        for track in ctx.tracks:
            if track.held:
                continue
            target = rejects / track.rejected if track.rejected else music
            target.mkdir(parents=True, exist_ok=True)
            if track.replaces and library and not track.rejected:  # the old file leaves first, so the new one can take its name
                library.retire(Path(track.replaces))
            dest = paths.free_name(target / track.path.name)
            shutil.move(track.path, dest)
            if library and not track.rejected:
                library.moved(track.path, dest)
            track.path = dest
            if track.rejected:
                rejected += 1
            else:
                moved += 1
        ctx.log(f"Moved {moved} files into {music}, {rejected} into {rejects}")
        _remove_empty_folders(paths.COMPLETE)


def _remove_empty_folders(root: Path) -> None:
    """Downloads arrive inside the uploader's album folder, which is left empty once filed."""
    for folder in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()  # only succeeds when empty
        except OSError:
            pass
