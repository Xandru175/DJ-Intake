"""SoundCloud playlists and profiles (a profile brings its likes and reposts), through the same
public API the SoundCloud website uses.

Breaks if SoundCloud changes its site; the fix is usually in _client_id.
"""

import json
import re
import urllib.parse

from . import Source
from .web import fetch, fetch_json

API = "https://api-v2.soundcloud.com"
LINK = re.compile(r"(?:https?://)?(?:www\.|m\.|on\.)?soundcloud\.com/\S+")
# upload tags no file on Soulseek carries: "[FREE DOWNLOAD]", "(F/D)", "[FREEBIE]", "*SUPPORTED BY ...*"
PROMO = re.compile(r"\s*(?:[\[(][^\])]*\b(?:free|f/d|patreon|supported by)[^\])]*[\])]|\*[^*]*\*|\s+free\s*(?:download|dl)\s*$)", re.I)
MIX_MINUTES = 15  # a liked or reposted upload longer than this is a DJ mix, not a track to bring in


class SoundCloud(Source):
    name = "SoundCloud"

    def accepts(self, text: str) -> bool:
        return bool(LINK.match(text))

    def tracks(self, text: str) -> list[tuple[str, str]]:
        client = _client_id()
        url = text if text.startswith("http") else f"https://{text}"
        url = re.sub(r"/(likes|reposts|tracks)/?$", "", url.split("?")[0])
        found = fetch_json(f"{API}/resolve?url={urllib.parse.quote(url)}&client_id={client}")
        if found.get("kind") == "user":
            self.title = found.get("username") or ""
            return _picked(found["id"], client)
        if found.get("kind") != "playlist":
            raise ValueError("That SoundCloud link is not a playlist or a profile")
        playlist = found
        self.title = playlist.get("title") or ""
        full = {t["id"]: t for t in playlist["tracks"] if "title" in t}
        missing = [str(t["id"]) for t in playlist["tracks"] if "title" not in t]
        for start in range(0, len(missing), 50):
            ids = ",".join(missing[start:start + 50])
            for track in fetch_json(f"{API}/tracks?ids={ids}&client_id={client}"):
                full[track["id"]] = track
        return [_names(full[t["id"]]) for t in playlist["tracks"] if t["id"] in full]


def _picked(user: int, client: str) -> list[tuple[str, str]]:
    """A profile's likes, then its reposts, without its DJ mixes."""
    seen, picked = set(), []
    for path in (f"/users/{user}/likes", f"/stream/users/{user}/reposts"):
        for item in _pages(path, client):
            track = item.get("track")
            if not track or track["id"] in seen or track.get("duration", 0) > MIX_MINUTES * 60000:
                continue
            seen.add(track["id"])
            picked.append(_names(track))
    return picked


def _pages(path: str, client: str):
    link = f"{API}{path}?limit=200&client_id={client}"
    while link:
        page = fetch_json(link)
        yield from page.get("collection", [])
        link = page.get("next_href") and f"{page['next_href']}&client_id={client}"


def _client_id() -> str:
    page = fetch("https://soundcloud.com/discover")
    hydration = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);</script>", page, re.S)
    for item in json.loads(hydration.group(1)) if hydration else []:
        if item.get("hydratable") == "apiClient":
            return item["data"]["id"]
    raise ValueError("SoundCloud changed its site, the reader needs updating")


def _names(track: dict) -> tuple[str, str]:
    title = PROMO.sub("", track["title"]).strip(" -") or track["title"]
    if " - " in title:  # the uploader is often a label or a remixer, so "Artist - Title" names the artist
        before, after = title.split(" - ", 1)
        return before.strip(), after.strip()
    artist = (track.get("publisher_metadata") or {}).get("artist") or ""
    return artist or track["user"]["username"], title
