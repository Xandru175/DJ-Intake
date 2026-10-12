import re
from difflib import SequenceMatcher
from pathlib import Path

import mutagen

from . import Context, Setting, Step
from .. import audio, wanted

JUNK = re.compile(r"^\s*\d{1,3}\s*[-._)]\s*|\s*[\[(](?:www\.|https?:|free\s*download|\d{3}\s*kbps)[^\])]*[\])]", re.I)
BAD_CHARS = re.compile(r'[<>:"/\|?*]')
SPOTIFY_MIX = re.compile(r"\s+-\s+(.*\b(?:mix|edit|remix|dub|version|rework|vip|bootleg|flip)\b.*)$", re.I)


class Tags(Step):
    id = "tags"
    title = "Fix names and tags"
    description = "Names from your playlists first, then from the filename. Renames to Artist - Title (Mix)."
    order = 40
    settings = [
        Setting("match", "Playlist match at least", 85, "%"),
        Setting("write_genre", "Write genre (file tag and rekordbox)", "0", kind="tick"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        threshold = float(values["match"]) / 100
        trusted = wanted.load()
        library = ctx.shared.get("library")
        for track in ctx.tracks:
            if track.rejected:
                continue
            tags = audio.read_tags(track.path)
            artist, title = _from_playlist(tags, track.path, trusted, threshold) or _from_file(tags, track.path)
            if not artist or not title:
                ctx.log(f"No artist and title found, left as is: {track.path.name}")
                continue
            genre = ctx.genre.name if ctx.genre and values.get("write_genre") == "1" else ""
            track.tags["genre"] = genre
            _write_tags(track.path, artist, title, genre)
            new = track.path.with_name(BAD_CHARS.sub("", f"{artist} - {title}") + track.path.suffix.lower())
            if str(new).lower() != str(track.path).lower():
                new = _free_name(new)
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


def _from_playlist(tags, path, trusted, threshold) -> tuple[str, str] | None:
    artist, title = _from_file(tags, path)
    have = audio.normalise(f"{artist} {title}")
    have_mix = audio.mix_tag(title, path.name)
    best, best_score = None, threshold
    for want_artist, want_title in trusted:
        score = SequenceMatcher(None, have, audio.normalise(f"{want_artist} {want_title}")).ratio()
        if score >= best_score:
            best, best_score = (want_artist, want_title), score
    if not best:
        return None
    want_artist, want_title = best
    base = SPOTIFY_MIX.sub("", want_title)
    mix = SPOTIFY_MIX.search(want_title)
    file_mix = re.findall(r"\(([^)]*)\)|\[([^\]]*)\]", title)
    file_mix = next((a or b for a, b in file_mix if audio.MIX_WORDS.search(a or b)), None)
    if have_mix and file_mix:  # the file says which mix it really is
        return want_artist, f"{base} ({file_mix})"
    if mix:
        return want_artist, f"{base} ({mix.group(1)})"
    return want_artist, want_title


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


def _free_name(path: Path) -> Path:
    n, candidate = 2, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate
