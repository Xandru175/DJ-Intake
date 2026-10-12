"""Playlist sources. Each module holds a Source subclass that recognises its own links or files.

Adding a platform means adding a module here; the wishlist picks it up automatically.
"""

import importlib
import pkgutil


class Source:
    name = ""
    note = ""  # set by tracks() when the result is worth a warning, such as a track limit

    def accepts(self, text: str) -> bool:
        raise NotImplementedError

    def tracks(self, text: str, values: dict) -> list[tuple[str, str]]:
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
