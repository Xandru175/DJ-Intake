"""SoundCloud playlists, through the same public API the SoundCloud website uses.

Breaks if SoundCloud changes its site; the fix is usually in _client_id.
"""

import json
import re
import urllib.parse

from . import Source
from .web import fetch, fetch_json

API = "https://api-v2.soundcloud.com"
LINK = re.compile(r"(?:https?://)?(?:www\.|m\.|on\.)?soundcloud\.com/\S+")


class SoundCloud(Source):
    name = "SoundCloud"

    def accepts(self, text: str) -> bool:
        return bool(LINK.match(text))

    def tracks(self, text: str, values: dict) -> list[tuple[str, str]]:
        client = _client_id()
        url = text if text.startswith("http") else f"https://{text}"
        playlist = fetch_json(f"{API}/resolve?url={urllib.parse.quote(url)}&client_id={client}")
        if playlist.get("kind") != "playlist":
            raise ValueError("That SoundCloud link is not a playlist")
        full = {t["id"]: t for t in playlist["tracks"] if "title" in t}
        missing = [str(t["id"]) for t in playlist["tracks"] if "title" not in t]
        for start in range(0, len(missing), 50):
            ids = ",".join(missing[start:start + 50])
            for track in fetch_json(f"{API}/tracks?ids={ids}&client_id={client}"):
                full[track["id"]] = track
        return [_names(full[t["id"]]) for t in playlist["tracks"] if t["id"] in full]


def _client_id() -> str:
    page = fetch("https://soundcloud.com/discover")
    hydration = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);</script>", page, re.S)
    for item in json.loads(hydration.group(1)) if hydration else []:
        if item.get("hydratable") == "apiClient":
            return item["data"]["id"]
    raise ValueError("SoundCloud changed its site, the reader needs updating")


def _names(track: dict) -> tuple[str, str]:
    title = track["title"]
    artist = (track.get("publisher_metadata") or {}).get("artist") or ""
    if " - " in title:
        before, after = title.split(" - ", 1)
        if not artist or artist.lower() in before.lower():
            return before, after
    return artist or track["user"]["username"], title
