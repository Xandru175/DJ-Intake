"""Genre profiles. Each module holds a Genre subclass with its own analysis values.

The guide asks for the genre of each run; the values are tuned here in code, not in
the guide. Adding a genre means adding a module here.
"""

import importlib
import pkgutil


class Genre:
    id = ""
    name = ""
    order = 0
    bpm_min = 0  # BPM; the beatgrid never picks a tempo outside this range
    bpm_max = 0
    cue_bars = 16  # bars from the hotcue to the drop


def discover() -> list[Genre]:
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return sorted((cls() for cls in Genre.__subclasses__()), key=lambda g: g.order)
