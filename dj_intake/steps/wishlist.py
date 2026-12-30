from pathlib import Path

from . import Context, Setting, Step, duplicates
from .. import library, paths, sources, wanted as wanted_store


class Wishlist(Step):
    id = "wishlist"
    title = "Playlist"
    description = ("Lists the playlist's tracks that are not in the library yet, one per line, ready to search. "
                   "Asks what to do with each one you already have.")
    order = 5
    working = "Reading the playlist"
    optional = False
    settings = [
        Setting("playlist", "Playlist link or CSV", "", kind="link"),
        Setting("rekordbox", "Rekordbox playlist", "", kind="playlist", hint="The link's own name"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        text = values["playlist"].strip().strip('"')
        if not text:
            ctx.log("No playlist given, skipped")
            return
        source, wanted = sources.read(text)
        wanted_store.remember(wanted)
        name = values["rekordbox"].strip() or source.title
        if name:  # tracks you already have join the downloads in this playlist
            ctx.shared["playlist"] = name
        owned = library.shared(ctx)
        have = [(pair, path) for pair in wanted for path in [owned.find_name(*pair)] if path]
        choices = ctx.choose("You already have these", duplicates.HINT,
                             [f"{artist} - {title}  (yours: {Path(path).name})" for (artist, title), path in have],
                             duplicates.OPTIONS) if have else []
        again = set()  # tracks you have that are downloaded anyway
        for (pair, path), choice in zip(have, choices):
            if choice == duplicates.USE_MINE:
                ctx.shared.setdefault("owned", []).append(path)
            else:  # the duplicates check finds the answer here once the file is in
                ctx.shared.setdefault("answered", {})[path] = choice
                again.add(pair)
        named = {pair for pair, _ in have}
        missing = [pair for pair in wanted if pair not in named or pair in again]
        ctx.shared["missing"] = missing  # what the download step fetches
        output = paths.WISHLIST
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("".join(f"{a} - {t}\n" for a, t in missing), encoding="utf-8")
        ctx.log(f"{source.name}: {len(wanted)} tracks, {len(have)} already yours, {len(missing)} to download, "
                f"written to {output}")
        if source.note:
            ctx.log(source.note)
