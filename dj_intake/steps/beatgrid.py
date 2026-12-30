"""Beatgrid and BPM: Beat This! finds beats and downbeats, then one fixed-tempo grid is fitted.

Drum & Bass and Dubstep are produced at one fixed, almost always whole-number BPM, so a
single tempo and a single phase describe the whole track. Only BPMs inside the genre's
range are tried, which settles half and double tempo (87 or 348 for a 174 track).
"""

from pathlib import Path

import numpy as np
import soundfile as sf

from . import Context, Step
from .. import audio, system

MODEL = system.TOOLS / "beat_this-final0.ckpt"  # packed into the app people download

FIT_AT_LEAST = 0.5  # how well beats must line up with the genre's best BPM (0 to 1); below: ask
ANY_GENRE_BPM = (100, 200)  # where to look for the BPM that does fit, when the genre's range doesn't
REFINE_WINDOW_SECONDS = 0.05  # the beat model works in 20 ms steps; search this far either side, in 1 ms steps
BUSIEST_BARS = 0.5  # share of bars, by drum-hit energy, the millisecond pass listens to
ONSET_HOP_SECONDS = 0.001  # resolution of the drum-hit curve
TEMPO_STEPS = (1, 0.5, 0.1, 0.01)  # BPM steps tried plainest first: whole, half, tenth, hundredth
PLAIN_TEMPO_SHARE = 0.97  # a plainer tempo wins if beats line up with it at least this well, against the best
START_SNAP_SECONDS = 0.010  # a first downbeat this close before a whole bar moves to 0, the nudge you'd do by hand
GRID_OFFSET_SECONDS = 0.005  # every format: where rekordbox's beat sits against the drum hit; tuned on your library
# an MP3 gets more on top, since rekordbox starts it at another point than our decoder: audio.rekordbox_lead


class Beatgrid(Step):
    id = "beatgrid"
    title = "Beat grids"
    description = "One fixed tempo inside the genre's BPM range, first downbeat on bar one."
    order = 60
    working = "Setting beat grids"
    hold_title = "Doesn't fit the genre"
    hold_choices = ("Leave it to rekordbox", "Use the BPM that fits")

    def decided(self, track, ticked: bool) -> None:
        track.cleared.add(self.id)
        track.tags["grid"] = track.tags.pop("grid_suggested") if ticked else None

    def run(self, ctx: Context, values: dict) -> None:
        for track in ctx.each(ctx.tracks):
            if track.skip or self.id in track.cleared:
                continue
            try:
                beats, downbeats = detect(ctx, track.path)
                grid = grid_for(track.path, beats, downbeats, ctx.genre.bpm_min, ctx.genre.bpm_max)
                if grid["fit"] < FIT_AT_LEAST:
                    suggested = grid_for(track.path, beats, downbeats, *ANY_GENRE_BPM)
                    track.tags["grid_suggested"] = suggested
                    self.hold(track, f"doesn't fit {ctx.genre.name}, fits {suggested['bpm']:g} BPM")
                    ctx.log(f"Doesn't fit {ctx.genre.name}, held for your decision: {track.path.name}")
                    continue
            except Exception as error:  # one bad file must not stop the batch
                ctx.log(f"No beatgrid ({error}), rekordbox will analyse it: {track.path.name}")
                continue
            track.tags["grid"] = grid
            ctx.log(f"{grid['bpm']:g} BPM, first downbeat {grid['start']:.3f} s: {track.path.name}")


def detect(ctx: Context, path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Beat and downbeat times in seconds."""
    if "beat_model" not in ctx.shared:
        from beat_this.inference import File2Beats  # slow import, only when a grid is needed

        ctx.log("Loading the beat model")
        model = str(MODEL) if MODEL.exists() else "final0"  # by name, it is downloaded the first time
        ctx.shared["beat_model"] = File2Beats(checkpoint_path=model, device="cpu", dbn=False)
    beats, downbeats = ctx.shared["beat_model"](str(path))
    return np.asarray(beats, float), np.asarray(downbeats, float)


def grid_for(path: Path, beats: np.ndarray, downbeats: np.ndarray, bpm_min: float, bpm_max: float) -> dict:
    """The grid rekordbox should get: fitted, refined to the millisecond, then offset to rekordbox's timeline."""
    grid = refine(path, fit(beats, downbeats, bpm_min, bpm_max))
    offset = GRID_OFFSET_SECONDS + audio.rekordbox_lead(path)
    bar = 4 * 60 / grid["bpm"]
    start = (grid["start"] + offset) % bar
    if bar - start <= START_SNAP_SECONDS:  # the track opens on a downbeat a hair before 0, which would wrap
        start = 0.0  # to the end of the bar and leave three lead-in beats: start the grid on a bar instead
    return {**grid, "start": round(start, 3)}


def fit(beats: np.ndarray, downbeats: np.ndarray, bpm_min: float, bpm_max: float) -> dict:
    """One fixed-tempo grid: {'bpm', 'start' (first downbeat, seconds), 'fit' (0 to 1)}.

    Every whole-number BPM in the genre's range is tried against all detected beats; the
    one they line up with best wins. A grid can't drift, missed or extra beats barely
    count, and half or double tempo detections still line up with the right BPM.
    """
    if len(beats) < 16:
        raise ValueError("too few beats found")
    whole = np.arange(np.floor(bpm_min), np.ceil(bpm_max) + 1)
    near = whole[int(np.argmax([abs(_coherence(beats, 60 / bpm)) for bpm in whole]))]
    # then every 0.01 BPM within one of it: some tracks sit at 178.5, and a 179 grid slides off them
    candidates = np.round(np.arange(near - 1, near + 1.001, 0.01), 2)
    strength = np.array([abs(_coherence(beats, 60 / bpm)) for bpm in candidates])
    best = int(np.argmax(strength))
    for step in TEMPO_STEPS:  # the plainest tempo that fits about as well wins, so noise can't pick 178.51
        plain = np.flatnonzero(np.isclose(candidates / step, np.round(candidates / step)))
        top = plain[int(np.argmax(strength[plain]))]
        if strength[top] >= PLAIN_TEMPO_SHARE * strength[best]:
            best = top
            break
    bpm = float(candidates[best])
    period = 60 / bpm

    # phase: where the beats sit inside one beat period
    phase = (np.angle(_coherence(beats, period)) % (2 * np.pi)) / (2 * np.pi) * period

    # which beat of the bar is beat one: the position most downbeats agree on
    if len(downbeats):
        position = np.round((downbeats - phase) / period).astype(int) % 4
        first = int(np.bincount(position, minlength=4).argmax())
    else:
        first = 0
    start = (phase + first * period) % (4 * period)
    return {"bpm": bpm, "start": round(float(start), 3), "fit": round(float(strength[best]), 2)}


def refine(path: Path, grid: dict) -> dict:
    """Slide the grid, BPM fixed, to where it lands hardest on the drum hits, to the millisecond.

    Only the busiest bars count (the drops and main sections), so a pulsing synth in an
    intro or breakdown can't pull the grid off the drums.
    """
    onsets, hop, lag = onset_curve(path)
    period = 60 / grid["bpm"]
    frames = np.arange(len(onsets))
    beats = (grid["start"] % period) + np.arange(0, len(onsets) * hop, period)
    bar_energy = np.add.reduceat(onsets, np.minimum((beats[::4] / hop).astype(int), len(onsets) - 1))
    busy_bars = np.flatnonzero(bar_energy >= np.quantile(bar_energy, 1 - BUSIEST_BARS))
    keep = np.isin(np.arange(len(beats)) // 4, busy_bars)
    best, best_score = grid["start"], -1.0
    for shift in np.arange(-REFINE_WINDOW_SECONDS, REFINE_WINDOW_SECONDS + 1e-9, ONSET_HOP_SECONDS):
        times = beats[keep] + shift
        score = float(np.interp((times - lag) / hop, frames, onsets).sum())
        if score > best_score:
            best, best_score = grid["start"] + shift, score
    return {**grid, "start": round(float(best % (4 * period)), 3)}


def onset_curve(path: Path) -> tuple[np.ndarray, float, float]:
    """How sharply the level rises (spectral flux), every ONSET_HOP_SECONDS, and the curve's lag:
    a hit shows up once it reaches the middle of the analysis window, not when it starts."""
    audio, rate = sf.read(str(path), always_2d=True, dtype="float32")
    mono = audio.mean(axis=1)
    hop = max(1, int(rate * ONSET_HOP_SECONDS))
    size = 1024
    count = (len(mono) - size) // hop
    frames = np.lib.stride_tricks.as_strided(mono, (count, size), (mono.strides[0] * hop, mono.strides[0]))
    flux = np.empty(count, np.float32)
    window = np.hanning(size).astype(np.float32)
    previous = None
    for start in range(0, count, 4096):  # in blocks, to keep memory low
        block = np.log1p(np.abs(np.fft.rfft(frames[start:start + 4096] * window, axis=1)))
        before = np.vstack([block[:1] if previous is None else previous, block[:-1]])
        flux[start:start + len(block)] = np.maximum(block - before, 0).sum(axis=1)
        previous = block[-1:]
    return flux, hop / rate, size / 2 / rate


def _coherence(times: np.ndarray, period: float) -> complex:
    """How tightly the times line up on a grid of this period (length 0 to 1), and where (angle)."""
    return complex(np.mean(np.exp(2j * np.pi * times / period)))
