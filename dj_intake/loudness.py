"""Drop-matched gain: how loud a track's drop is, and the rekordbox gain that puts it at your level.

Loudness is K-weighted power (the ITU BS.1770 broadcast curve), measured in the frequency domain, of
16-bar stretches. The absolute numbers mean something only with this same measure: TARGET is the
median of (measure + gain) over 300 DnB tracks whose gain you set by ear (30th November 26).

The drop is the loudest 16 bars, unless the first drop (hotcue A + 16 bars) is clearly quieter:
then the first drop sets the gain, which matched your ears better. A first drop with far less bass
than the loudest part is a build-up, not a drop (A landed early), so the loudest part is used.
"""

import json
import os
from pathlib import Path

import numpy as np

TARGET = 61.34
FIRST_DROP_GAP = 1.5  # dB the first drop must be under the loudest 16 bars to set the gain
BUILDUP_BASS_GAP = 6.0  # dB of bass under the loudest 16 bars that marks a build-up, not a drop
BARS = 16
CUE_BARS_BEFORE_DROP = 16  # hotcue A sits this many bars before the first drop
BASS_HZ = 150
FRAME = 0.1  # seconds per analysis frame
CACHE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "loudness.json"


def measure(path: Path, bpm: float, cue_a: float | None) -> dict:
    """K-weighted and bass loudness (dB) of the loudest 16 bars, and of the first drop when hotcue A is set."""
    import soundfile as sf

    audio, rate = sf.read(str(path), always_2d=True, dtype="float32")
    size = int(rate * FRAME)
    count = len(audio) // size
    frames = audio[: count * size].reshape(count, size, audio.shape[1])
    spectrum = (np.abs(np.fft.rfft(frames * np.hanning(size)[None, :, None], axis=1)) ** 2).sum(axis=2)
    freqs = np.fft.rfftfreq(size, 1 / rate)
    power = {"k": spectrum @ _k_weight(freqs, rate), "bass": spectrum @ (freqs < BASS_HZ).astype(float)}
    bar = 240 / bpm
    window = max(1, int(BARS * bar / FRAME))
    if count <= window:
        raise ValueError("shorter than 16 bars")
    out = {}
    for name, p in power.items():
        out[f"{name}_max"] = _db(np.convolve(p, np.ones(window) / window, mode="valid").max())
        if cue_a is not None:
            first = int((cue_a + CUE_BARS_BEFORE_DROP * bar) / FRAME)
            if first + window <= count:
                out[f"{name}_drop"] = _db(p[first:first + window].mean())
    return out


def gain(m: dict) -> tuple[float, str]:
    """(rekordbox gain in dB, which part set it: "loudest", "first drop" or "build-up")."""
    loudest = TARGET - m["k_max"]
    if "k_drop" not in m or m["k_max"] - m["k_drop"] <= FIRST_DROP_GAP:
        return loudest, "loudest"
    if m["bass_max"] - m["bass_drop"] > BUILDUP_BASS_GAP:
        return loudest, "build-up"
    return TARGET - m["k_drop"], "first drop"


def key(path: Path, bpm: float, cue_a: float | None) -> str:
    """The cache key for one measure: the file as it is now, its tempo and its hotcue A."""
    return json.dumps([str(path), path.stat().st_mtime, round(bpm, 2), None if cue_a is None else round(cue_a, 3)])


def load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache), encoding="utf-8")


def _db(p: float) -> float:
    return float(10 * np.log10(max(p, 1e-12)))


def _k_weight(freqs: np.ndarray, rate: int) -> np.ndarray:
    """|H|^2 of the BS.1770 high-shelf pre-filter and RLB high-pass, designed for any sample rate."""
    def biquad(b, a):
        z = np.exp(-2j * np.pi * freqs / rate)
        return np.abs((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)) ** 2

    A, w0, q = 10 ** (4.0 / 40), 2 * np.pi * 1500.0 / rate, 1 / np.sqrt(2)  # +4 dB shelf at 1.5 kHz
    alpha, c, r = np.sin(w0) / (2 * q), np.cos(w0), 2 * np.sqrt(A)
    shelf = biquad([A * ((A + 1) + (A - 1) * c + r * alpha), -2 * A * ((A - 1) + (A + 1) * c),
                    A * ((A + 1) + (A - 1) * c - r * alpha)],
                   [(A + 1) - (A - 1) * c + r * alpha, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - r * alpha])
    w0 = 2 * np.pi * 38.0 / rate  # high-pass at 38 Hz, Q 0.5
    alpha, c = np.sin(w0) / (2 * 0.5), np.cos(w0)
    highpass = biquad([(1 + c) / 2, -(1 + c), (1 + c) / 2], [1 + alpha, -2 * c, 1 - alpha])
    return shelf * highpass
