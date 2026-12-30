"""Apple Music playlists, from the public playlist page.

The page carries the first 100 or so tracks. Breaks if Apple changes the page.
"""

import html
import json
import re

from . import Source
from .web import fetch

LINK = re.compile(r"(?:https?://)?music\.apple\.com/\S+/playlist/\S+")
NAME = re.compile(r'<meta name="apple:title" content="([^"]*)"')
DATA = re.compile(r'id="serialized-server-data">(.*?)</script>', re.S)


class AppleMusic(Source):
    name = "Apple Music"

    def accepts(self, text: str) -> bool:
        return bool(LINK.match(text))

    def tracks(self, text: str) -> list[tuple[str, str]]:
        page = fetch(text if text.startswith("http") else f"https://{text}")
        data = DATA.search(page)
        if not data:
            raise ValueError("Apple changed its playlist page, the reader needs updating")
        name = NAME.search(page)
        self.title = html.unescape(name.group(1)).strip() if name else ""
        found, seen = [], set()

        def walk(node):
            if isinstance(node, dict):
                if "artistName" in node and "title" in node and node.get("id") not in seen:
                    seen.add(node.get("id"))
                    found.append((node["artistName"], node["title"]))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(json.loads(data.group(1)))
        return found
