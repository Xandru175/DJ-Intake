"""Beatgrid and BPM: Beat This! finds beats and downbeats, then one fixed-tempo grid is fitted.

Drum & Bass and Dubstep are produced at one fixed, almost always whole-number BPM, so a
single tempo and a single phase describe the whole track. The genre's BPM range settles
half and double tempo (87 or 348 for a 174 track).
"""

from pathlib import Path

import numpy as np

from . import Context, Step

WHOLE_BPM_WITHIN = 0.1  # BPM this close to a whole number is rounded to it
MP3_OFFSET_SECONDS = 0.0  # rekordbox and our decoder disagree on where an MP3 starts; tuned on your library


class Beatgrid(Step):
    id = "beatgrid"
    title = "Beatgrid and BPM"
    description = "One fixed tempo inside the genre's BPM range, first downbeat on bar one."
    order = 60

    def run(self, ctx: Context, values: dict) -> None:
        for track in ctx.tracks:
            if track.skip:
                continue
            try:
                beats, downbeats = detect(ctx, track.path)
                grid = fit(beats, downbeats, ctx.genre.bpm_min, ctx.genre.bpm_max)
            except Exception as error:  # one bad file must not stop the batch
                ctx.log(f"No beatgrid ({error}), rekordbox will analyse it: {track.path.name}")
                continue
            if track.path.suffix.lower() == ".mp3":
                grid["start"] += MP3_OFFSET_SECONDS
            track.tags["grid"] = grid
            note = "" if grid["in_range"] else f", outside the {ctx.genre.name} range"
            ctx.log(f"{grid['bpm']:g} BPM, first downbeat {grid['start']:.3f} s{note}: {track.path.name}")


def detect(ctx: Context, path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Beat and downbeat times in seconds."""
    if "beat_model" not in ctx.shared:
        from beat_this.inference import File2Beats  # slow import, only when a grid is needed

        ctx.log("Loading the beat model")
        ctx.shared["beat_model"] = File2Beats(checkpoint_path="final0", device="cpu", dbn=False)
    beats, downbeats = ctx.shared["beat_model"](str(path))
    return np.asarray(beats, float), np.asarray(downbeats, float)


def fit(beats: np.ndarray, downbeats: np.ndarray, bpm_min: float, bpm_max: float) -> dict:
    """One fixed-tempo grid: {'bpm', 'start' (first downbeat, seconds), 'in_range'}."""
    if len(beats) < 16:
        raise ValueError("too few beats found")
    period = float(np.median(np.diff(beats)))
    bpm = _fold(60 / period, bpm_min, bpm_max)
    period = 60 / bpm

    # least-squares tempo over the whole track: beat time against beat number
    # numbered gap by gap, so a missed or doubled beat shifts the count by whole beats only
    numbers = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(beats) / period)))])
    slope, _ = np.polyfit(numbers, beats, 1)
    bpm = 60 / slope
    if abs(bpm - round(bpm)) < WHOLE_BPM_WITHIN:
        bpm = float(round(bpm))
    else:
        bpm = round(bpm, 2)
    period = 60 / bpm

    # phase: where the beats sit inside one beat period, as a circular mean
    angles = 2 * np.pi * (beats % period) / period
    phase = (np.angle(np.mean(np.exp(1j * angles))) % (2 * np.pi)) / (2 * np.pi) * period

    # which beat of the bar is beat one: the position most downbeats agree on
    if len(downbeats):
        position = np.round((downbeats - phase) / period).astype(int) % 4
        first = int(np.bincount(position, minlength=4).argmax())
    else:
        first = 0
    start = (phase + first * period) % (4 * period)
    return {"bpm": float(bpm), "start": round(float(start), 3), "in_range": bool(bpm_min <= bpm <= bpm_max)}


def _fold(bpm: float, low: float, high: float) -> float:
    """Halve or double into the range when that lands inside it."""
    while bpm > high and bpm / 2 >= low * 0.95:
        bpm /= 2
    while bpm < low and bpm * 2 <= high * 1.05:
        bpm *= 2
    return bpm
