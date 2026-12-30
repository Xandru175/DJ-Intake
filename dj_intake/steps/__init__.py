"""Pipeline steps.

Each step is a Step subclass in its own module in this package. Steps are
discovered automatically, so adding a file here adds a switch under More.
"""

import importlib
import pkgutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class Setting:
    key: str
    label: str
    default: object  # or a function giving it for the genre
    unit: str = ""
    kind: str = "text"  # text, folder (adds a Browse button), secret (hidden), tick ("1" or "0"), rules (hotcues),
    # playlist (pick a rekordbox playlist or type a new name), or link (asked on the first page, not under More)
    per_genre: bool = False  # remembered separately for each genre
    hint: str = ""  # shown in the empty field


@dataclass
class Track:
    path: Path
    tags: dict = field(default_factory=dict)
    record: dict | None = None  # library record: fingerprint, duration, mix
    rejected: str | None = None  # reason, also the reject subfolder name
    held: str | None = None  # why it waits for your decision after the run; the file stays where it is
    held_by: str | None = None  # id of the step that held it
    cleared: set = field(default_factory=set)  # ids of steps whose hold you overruled by keeping it
    same: str | None = None  # the library file this one sounds the same as
    replaces: str | None = None  # the library file this one takes the place of, in rekordbox too
    carry: float | None = None  # set when it replaces a copy of the same recording: the rekordbox track is kept,
    # with its cues, plays and tags, and its cues move this many seconds to fit the new file
    instead: str | None = None  # the library file that goes in the playlist in this one's place
    playlist: str | None = None  # set on a download that finished after its own run: the playlist it was for

    @property
    def skip(self) -> bool:
        return bool(self.rejected or self.held)


@dataclass
class Context:
    tracks: list[Track]
    log: Callable[[str], None]
    shared: dict = field(default_factory=dict)
    genre: object = None  # the Genre chosen for this run, with its analysis values
    music_folders: list[Path] = field(default_factory=list)  # every genre's music folder
    # pauses the run until something is done: (what to do, whether it is done). True once it is, False to go on without
    ask: Callable[[str, Callable[[], bool]], bool] = lambda text, done: False
    # pauses the run on a list of things to decide: (heading, hint, rows, options) gives the option
    # picked for each row. The first option is the default, and the answer when nobody can be asked.
    choose: Callable[[str, str, list[str], tuple[str, ...]], list[str]] = (
        lambda heading, hint, rows, options: [options[0]] * len(rows))
    progress: Callable[[int, int], None] = lambda done, total: None  # tracks done and in all, for the bar
    show: Callable[[str, str], None] = lambda track, state: None  # a playlist track's line while it is fetched

    def each(self, items, total: int | None = None):
        """The items one by one, moving the run's progress bar as each is finished."""
        total = len(items) if total is None else total
        self.progress(0, total)
        for done, item in enumerate(items, 1):
            yield item
            self.progress(done, total)

    def existing(self) -> list[str]:
        """Library files that go in a playlist as they are: the tracks you already have."""
        return list(dict.fromkeys(self.shared.get("owned", []) + [t.instead for t in self.tracks if t.instead]))

    def playlist(self) -> str:
        """The run's rekordbox playlist: the one named for it, or one named after the day."""
        return self.shared.get("playlist") or time.strftime("%Y-%m-%d")

    def by_playlist(self) -> dict[str, list[str]]:
        """The files for each rekordbox playlist, the run's own first. A download that finished after its own
        run goes in the playlist it was fetched for, and so does the library file used in its place."""
        lists = {self.playlist(): []}
        for track in self.tracks:
            if not track.skip:
                lists.setdefault(track.playlist or self.playlist(), []).append(str(track.path))
        lists[self.playlist()] += self.shared.get("owned", [])
        for track in self.tracks:
            if track.instead:
                lists.setdefault(track.playlist or self.playlist(), []).append(track.instead)
        return {name: list(dict.fromkeys(files)) for name, files in lists.items()}


class Step:
    id = ""
    title = ""
    description = ""
    order = 0
    working = ""  # the heading while it runs, such as "Setting beat grids"; blank uses the title
    default_on = True  # done the first time the app opens
    optional = True  # False: always runs, no switch in the app
    standalone = False  # True: not part of the intake; More offers it as a job of its own
    rekordbox = False  # True: only runs where rekordbox is installed
    needs = ""  # id of a step that must be on for this one to run
    hold_title = ""  # heading of the question about files this step holds, after the run
    hold_hint = ""  # what the choices mean, under the heading, where their names are not enough
    hold_choices = ("Leave out", "Keep")  # per held file, first is the default: decided() gets False or True
    hold_options: tuple[str, ...] = ()  # set: these choices instead, first is default; decided() gets the one picked
    reject_folder = ""  # where held files you do not keep go

    def hold(self, track: "Track", reason: str) -> bool:
        """Hold the track for a decision, unless you already chose to keep it. True if held."""
        if self.id in track.cleared:
            return False
        track.held, track.held_by = reason, self.id
        return True

    def decided(self, track: "Track", keep) -> None:
        """Apply your choice for a held file. By default True keeps it and False rejects it.
        A step with hold_options gets the option picked, not True or False."""
        if keep:
            track.cleared.add(self.id)
        else:
            track.rejected = self.reject_folder
    settings: list[Setting] = []

    def check(self, values: dict) -> str:
        """A problem to fix before the run starts, or an empty string."""
        return ""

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
