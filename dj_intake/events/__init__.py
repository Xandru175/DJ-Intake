"""Events: things that happen in a track (a drop, a breakdown ending), found by pattern.

Each module holds an Event subclass. Hotcue rules in the guide pick events by name, so
adding a module here adds a choice to the rules list. Events see the track as bars on
its beatgrid, measured once per track (Bars).
"""

import importlib
import pkgutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

BASS_HZ = 150  # below this counts as bass (kick and sub)
FRAME_SECONDS = 0.02  # analysis resolution inside a bar


@dataclass
class Found:
    bar: int  # bar number from the grid's first downbeat (bar 0); negative before it
    confidence: float  # 0 to 1


class Event:
    id = ""
    name = ""
    purpose = "mix-in"  # mix-in or mix-out: picks the colour family a new rule starts with

    def find(self, bars: "Bars", genre) -> list[Found]:
        raise NotImplementedError


class Bars:
    """The track cut into bars on its grid, with what each bar sounds like."""

    def __init__(self, path: Path, bpm: float, start: float):
        audio, rate = sf.read(str(path), always_2d=True, dtype="float32")
        mono = audio.mean(axis=1)
        self.seconds = 240 / bpm
        self.start = start
        self.first = int(np.floor(-start / self.seconds))  # number of the earliest bar: 0, or negative for a pickup
        size = int(rate * FRAME_SECONDS)
        count = len(mono) // size
        frames = mono[: count * size].reshape(count, size)
        spectrum = np.abs(np.fft.rfft(frames * np.hanning(size), axis=1)) ** 2
        freqs = np.fft.rfftfreq(size, 1 / rate)
        level = spectrum.sum(axis=1)
        bass = spectrum[:, freqs < BASS_HZ].sum(axis=1)
        flux = np.r_[0, np.maximum(np.diff(np.log1p(spectrum), axis=0), 0).sum(axis=1)]
        bar_of_frame = np.floor((np.arange(count) * FRAME_SECONDS - start) / self.seconds).astype(int) - self.first
        total = bar_of_frame.max() + 1
        per_bar = lambda values: np.bincount(bar_of_frame, values, total) / np.maximum(np.bincount(bar_of_frame, None, total), 1)
        self.level = per_bar(level)  # loudness
        self.bass = per_bar(bass)  # kick and sub
        self.hits = per_bar(flux)  # drum density
        self.count = total

    def index(self, bar: int) -> int:
        return bar - self.first

    def time(self, bar: int) -> float:
        return self.start + bar * self.seconds

    def bar_numbers(self) -> range:
        return range(self.first, self.first + self.count)


def discover() -> list[Event]:
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
    return [cls() for cls in Event.__subclasses__()]
