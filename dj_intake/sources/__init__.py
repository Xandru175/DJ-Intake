"""Playlist sources. Each module holds a Source subclass that recognises its own links or files.

Adding a platform means adding a module here; the wishlist picks it up automatically.
"""

import importlib
import pkgutil
import urllib.error


class Source:
    name = ""
    note = ""  # set by tracks() when the result is worth a warning, such as a track limit
    title = ""  # set by tracks(): the playlist's own name

    def accepts(self, text: str) -> bool:
        raise NotImplementedError

    def tracks(self, text: str) -> list[tuple[str, str]]:
        """(artist, title) for every track in the playlist."""
        raise NotImplementedError


def detect(text: str) -> Source | None:
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    for cls in Source.__subclasses__():
        source = cls()
        if source.accepts(text):
            return source
    return None


def read(text: str) -> tuple[Source, list[tuple[str, str]]]:
    """The source a link or CSV belongs to, and its tracks. What the user can put right is a ValueError worth showing."""
    text = text.strip().strip('"')
    source = detect(text)
    if not source:
        raise ValueError("Paste a playlist link from Spotify, SoundCloud or Apple Music")
    try:
        found = source.tracks(text)
    except urllib.error.HTTPError as error:
        raise ValueError("That playlist is private or no longer exists" if error.code in (400, 401, 403, 404)
                         else f"{source.name} did not answer. Try again in a minute") from error
    except urllib.error.URLError as error:
        raise ValueError("No internet connection") from error
    if not found:
        raise ValueError("That playlist is empty or private")
    return source, found
