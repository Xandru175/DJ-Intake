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


@dataclass
class Track:
    path: Path
    tags: dict = field(default_factory=dict)
    rejected: str | None = None


@dataclass
class Context:
    tracks: list[Track]
    log: Callable[[str], None]


class Step:
    id = ""
    title = ""
    description = ""
    order = 0
    built = True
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
