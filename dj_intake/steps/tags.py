import re
from difflib import SequenceMatcher
from pathlib import Path

import mutagen

from . import Context, Setting, Step
from .. import audio, paths, wanted

JUNK = re.compile(r"^\s*\d{1,3}\s*[-._)]\s*|\s*[\[(](?:www\.|https?:|free\s*download|\d{3}\s*kbps)[^\])]*[\])]", re.I)
BAD_CHARS = re.compile(r'[<>:"/\\|?*]')  # not allowed in Windows filenames
AUTO_MATCH = 0.80  # this similar to a playlist track or more: use the playlist's name
ASK_MATCH = 0.50  # from here up to AUTO_MATCH: ask in the decision window; below: name from the file
SPOTIFY_MIX = re.compile(r"\s+-\s+(.*\b(?:mix|edit|remix|dub|version|rework|vip|bootleg|flip)\b.*)$", re.I)


class Tags(Step):
    id = "tags"
    title = "Fix names and tags"
    description = "Names from your playlists first, then from the filename. Renames to Artist - Title (Mix)."
    order = 40
    question = "Fix names and tags?"
    hold_title = "Check these names"
    hold_hint = "Ticked: use the playlist's name. Unticked: keep the name from the file."
    settings = [
        Setting("write_genre", "Write genre (file tag and rekordbox)", "0", kind="tick"),
    ]

    def decided(self, track, ticked: bool) -> None:
        track.cleared.add(self.id)
        track.tags["use_playlist_name"] = ticked

    def run(self, ctx: Context, values: dict) -> None:
        trusted = wanted.load()
        library = ctx.shared.get("library")
        downloaded = ctx.shared.get("downloaded", {})  # file: the playlist track it was downloaded for
        for track in ctx.tracks:
            if track.skip:
                continue
            tags = audio.read_tags(track.path)
            artist, title = _from_file(tags, track.path)
            fetched_for = downloaded.get(str(track.path).lower())
            if fetched_for:
                artist, title = _dj_name(fetched_for, title, audio.mix_tag(title, track.path.name))
            elif self.id in track.cleared:
                if track.tags.get("use_playlist_name"):
                    artist, title = track.tags["suggested"]
            elif trusted:
                suggested, score = _from_playlist(tags, track.path, trusted)
                if score >= AUTO_MATCH:
                    artist, title = suggested
                elif score >= ASK_MATCH:
                    track.tags["suggested"] = suggested
                    self.hold(track, f"{score:.0%} like {suggested[0]} - {suggested[1]}")
                    ctx.log(f"Name needs your decision: {track.path.name}")
                    continue
                else:
                    ctx.log(f"Closest playlist match only {score:.0%}, named from the file: {track.path.name}")
            if not artist or not title:
                ctx.log(f"No artist and title found, left as is: {track.path.name}")
                continue
            genre = ctx.genre.name if ctx.genre and values.get("write_genre") == "1" else ""
            track.tags["genre"] = genre
            _write_tags(track.path, artist, title, genre)
            new = track.path.with_name(BAD_CHARS.sub("", f"{artist} - {title}") + track.path.suffix.lower())
            if str(new).lower() != str(track.path).lower():
                new = paths.free_name(new)
                track.path.rename(new)
                if library:
                    library.moved(track.path, new)
                ctx.log(f"Renamed {track.path.name} to {new.name}")
                track.path = new
            if track.record:
                track.record.update(artist=artist, title=title)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", JUNK.sub("", text.replace("_", " "))).strip()


def _from_file(tags: dict, path: Path) -> tuple[str, str]:
    if tags["artist"] and tags["title"]:
        return tags["artist"].strip(), _clean(tags["title"])
    stem = _clean(path.stem)
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return artist.strip(), title.strip()
    return tags["artist"].strip(), tags["title"].strip() or stem


def _from_playlist(tags, path, trusted) -> tuple[tuple[str, str], float]:
    """The closest playlist track, named in DJ style, and how similar it is (0 to 1)."""
    artist, title = _from_file(tags, path)
    have = audio.normalise(f"{artist} {title}")
    have_mix = audio.mix_tag(title, path.name)
    best, best_score = trusted[0], -1.0
    for want_artist, want_title in trusted:
        score = SequenceMatcher(None, have, audio.normalise(f"{want_artist} {want_title}")).ratio()
        if score > best_score:
            best, best_score = (want_artist, want_title), score
    return _dj_name(best, title, have_mix), best_score


def _dj_name(best, title, have_mix) -> tuple[str, str]:
    want_artist, want_title = best
    base = SPOTIFY_MIX.sub("", want_title)
    mix = SPOTIFY_MIX.search(want_title)
    if _bracket_mix(want_title):  # "Title (X Bootleg)" names its version already: the download was matched to it
        return want_artist, want_title
    file_mix = _bracket_mix(title)
    if have_mix and file_mix:  # the file says which mix it really is
        return want_artist, f"{base} ({file_mix})"
    if mix:
        return want_artist, f"{base} ({mix.group(1)})"
    return want_artist, want_title


def _bracket_mix(title: str) -> str | None:
    """The version a title names in brackets, such as "Pirapus Bootleg" in "Smack Talk (Pirapus Bootleg)"."""
    found = re.findall(r"\(([^)]*)\)|\[([^\]]*)\]", title)
    return next((a or b for a, b in found if audio.MIX_WORDS.search(a or b)), None)


def _write_tags(path: Path, artist: str, title: str, genre: str) -> None:
    try:
        m = mutagen.File(path, easy=True)
        if m is None:
            return
        if m.tags is None:
            m.add_tags()
        m["artist"], m["title"] = artist, title
        if genre:
            m["genre"] = genre
        m.save()
    except Exception:
        pass  # formats without simple tags (some WAV/AIFF) keep the name in the filename only
