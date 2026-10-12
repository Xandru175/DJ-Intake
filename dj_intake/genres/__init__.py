"""Genre profiles. Each module holds a Genre subclass with its own analysis settings.

The menu asks for the genre of each run and shows that genre's settings. Adding a
genre means adding a module here.
"""

import importlib
import pkgutil

from ..steps import Setting


class Genre:
    id = ""
    name = ""
    order = 0
    settings: list[Setting] = []


def discover() -> list[Genre]:
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return sorted((cls() for cls in Genre.__subclasses__()), key=lambda g: g.order)
