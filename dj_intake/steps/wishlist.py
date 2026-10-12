from pathlib import Path

from . import Context, Setting, Step
from .. import audio, library, sources, wanted as wanted_store
from .duplicates import LIBRARY_FOLDERS


class Wishlist(Step):
    id = "wishlist"
    title = "Wishlist from a playlist"
    description = "Lists the playlist's tracks that are not in the library yet, one per line, ready to search."
    order = 5
    settings = [
        Setting("playlist", "Playlist link or CSV", "", kind="file"),
        Setting("output", "Wishlist file", r"F:\Soulseek\Wishlist.txt"),
        Setting("folders", "Library folders", LIBRARY_FOLDERS),
        Setting("spotify_client", "Spotify client ID", ""),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        text = values["playlist"].strip().strip('"')
        if not text:
            ctx.log("No playlist given, skipped")
            return
        source = sources.detect(text)
        if not source:
            ctx.log(f"Not a playlist link or CSV file this can read: {text}")
            return
        wanted = source.tracks(text, values)
        wanted_store.remember(wanted)
        have = library.shared(ctx, values["folders"]).names()
        missing = [(a, t) for a, t in wanted if not _in_library(a, t, have)]
        output = Path(values["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("".join(f"{a} - {t}\n" for a, t in missing), encoding="utf-8")
        ctx.log(f"{source.name}: {len(wanted)} tracks, {len(missing)} missing, written to {output}")


def _in_library(artist: str, title: str, have: set[tuple[str, str]]) -> bool:
    title = audio.normalise(title)
    artists = {audio.normalise(a) for a in artist.replace("&", ",").split(",")}
    return any(t == title and any(a and a in lib_artist for a in artists) for lib_artist, t in have)
