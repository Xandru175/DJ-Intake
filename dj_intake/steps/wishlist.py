from pathlib import Path

from . import Context, Setting, Step
from .. import library, paths, sources, wanted as wanted_store


class Wishlist(Step):
    id = "wishlist"
    title = "Wishlist from a playlist"
    description = "Lists the playlist's tracks that are not in the library yet, one per line, ready to search."
    order = 5
    settings = [
        Setting("playlist", "Playlist link or CSV", "", kind="file"),
        Setting("rekordbox", "Rekordbox playlist", "", kind="playlist"),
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
        name = values["rekordbox"].strip()
        if name:  # tracks you already have join the downloads in this playlist
            ctx.shared["playlist"] = name
        owned = library.shared(ctx)
        missing = []
        for artist, title in wanted:
            path = owned.find_name(artist, title)
            if path:
                ctx.shared.setdefault("owned", []).append(path)
            else:
                missing.append((artist, title))
        ctx.shared["missing"] = missing  # what the download step fetches
        output = paths.WISHLIST
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("".join(f"{a} - {t}\n" for a, t in missing), encoding="utf-8")
        ctx.log(f"{source.name}: {len(wanted)} tracks, {len(missing)} missing, written to {output}")
        if source.note:
            ctx.log(source.note)
