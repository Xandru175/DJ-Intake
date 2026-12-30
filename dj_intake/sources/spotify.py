"""Spotify playlists, from the public embed page. No account or developer app needed.

The embed page carries the first 100 tracks of a public playlist. Breaks if
Spotify changes the page.
"""

import json
import re

from . import Source
from .web import fetch

PLAYLIST_ID = re.compile(r"(?:open\.spotify\.com/(?:[\w-]+/)?(?:embed/)?playlist/|spotify:playlist:)([A-Za-z0-9]+)")
DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)
LIMIT = 100


class Spotify(Source):
    name = "Spotify"

    def accepts(self, text: str) -> bool:
        return bool(PLAYLIST_ID.search(text))

    def tracks(self, text: str) -> list[tuple[str, str]]:
        playlist = PLAYLIST_ID.search(text).group(1)
        data = DATA.search(fetch(f"https://open.spotify.com/embed/playlist/{playlist}"))
        if not data:
            raise ValueError("Spotify changed its embed page, the reader needs updating")
        try:
            entity = json.loads(data.group(1))["props"]["pageProps"]["state"]["data"]["entity"]
        except (KeyError, TypeError) as error:
            raise ValueError("That Spotify playlist is private or no longer exists") from error
        tracks = [(t.get("subtitle", "").replace("\xa0", " "), t["title"])
                  for t in entity.get("trackList", []) if t.get("title")]
        self.title = entity.get("name") or entity.get("title") or ""
        self.note = (f"Spotify only shows the first {LIMIT} tracks"
                     if len(tracks) >= LIMIT else "")
        return tracks
