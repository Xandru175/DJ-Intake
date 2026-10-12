"""Pipeline steps.

Each step is a Step subclass in its own module in this package. Steps are
discovered automatically, so adding a file here adds a row to the menu.
"""

import importlib
import pkgutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class Setting:
    key: str
    label: str
    default: object
    unit: str = ""
    kind: str = "text"  # text, file (adds a Browse button), secret (hidden) or tick (a tick box, "1" or "0")


@dataclass
class Track:
    path: Path
    tags: dict = field(default_factory=dict)
    record: dict | None = None  # library record: fingerprint, duration, mix
    rejected: str | None = None  # reason, also the reject subfolder name
    held: str | None = None  # waiting for your decision after the run, left where it is

    @property
    def skip(self) -> bool:
        return bool(self.rejected or self.held)


@dataclass
class Context:
    tracks: list[Track]
    log: Callable[[str], None]
    shared: dict = field(default_factory=dict)
    genre: object = None  # the Genre chosen for this run, with its analysis values


class Step:
    id = ""
    title = ""
    description = ""
    order = 0
    built = True
    default_on = True  # ticked the first time the menu opens
    optional = True  # False: always runs, no row in the menu
    settings: list[Setting] = []

    def run(self, ctx: Context, values: dict) -> None:
        raise NotImplementedError


def discover() -> list[Step]:
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    steps = [cls() for cls in _subclasses(Step) if cls.id]
    return sorted(steps, key=lambda s: s.order)


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)
