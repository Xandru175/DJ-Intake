"""Fingerprints, tags and real-quality checks shared by the steps.

The matching rules are the ones the library duplicate clean-up used, so intake
agrees with it about what counts as the same recording.
"""

import os
import re
import subprocess
from pathlib import Path

import mutagen
import numpy as np
import soundfile as sf

FPCALC = Path(__file__).resolve().parent.parent / "tools" / "fpcalc.exe"
BELOW_NORMAL_PRIORITY = 0x00004000
CREATE_NO_WINDOW = 0x08000000  # the app has no console, so each tool would open its own window
ITEM_SECONDS = 0.1238  # length of one Chromaprint item
MP3_OFFSET_SECONDS = 0.024  # MP3: rekordbox and our decoder start an MP3 at different points; tuned on your library
MP3_UNKNOWN_MODE_OFFSET_SECONDS = 0.0  # MP3 whose bitrate mode can't be read (first frames laid out differently), instead
LAME_OFFSET_SECONDS = 0.026  # MP3 with a LAME header, on top again: our decoder skips LAME's encoder delay, rekordbox doesn't
GAP_LISTEN_SECONDS = 40  # how much of each copy is compared to line two copies of a recording up
GAP_REACH_SECONDS = 5  # the furthest apart two copies may start
GAP_SURE = 0.3  # how alike the two must be once lined up (0 to 1); below: not sure, no gap given

MIX_WORDS = re.compile(
    r"\b(extended|radio|club|original|dub|vip|edit|remix|mix|rework|bootleg|flip|instrumental"
    r"|acapella|refix|remaster(ed)?|version|rmx)\b",
    re.I,
)

_POPCOUNT = np.array([bin(x).count("1") for x in range(1 << 16)], dtype=np.uint8)


def fingerprint(path: Path, seconds: int = 180) -> tuple[list[int], float] | None:
    result = subprocess.run(
        [str(FPCALC), "-raw", "-length", str(seconds), str(path)],
        capture_output=True, text=True, timeout=120, creationflags=BELOW_NORMAL_PRIORITY | CREATE_NO_WINDOW,
    )
    fp, duration = None, 0.0
    for line in result.stdout.splitlines():
        if line.startswith("DURATION="):
            duration = float(line[9:])
        elif line.startswith("FINGERPRINT="):
            fp = [int(x) for x in line[12:].split(",") if x]
    return (fp, duration) if fp else None


def _bits(x: np.ndarray) -> np.ndarray:
    return _POPCOUNT[x & 0xFFFF].astype(np.int32) + _POPCOUNT[x >> 16]


def similarity(a: np.ndarray, b: np.ndarray, max_offset: int = 120) -> tuple[float, int]:
    """Best match of b against a over small time offsets, as (similarity 0..1, offset in items)."""
    best = (0.0, 0)
    for off in range(-max_offset, max_offset + 1):
        x, y = (a[off:], b) if off >= 0 else (a, b[-off:])
        n = min(len(x), len(y))
        if n < 200:
            continue
        sim = 1 - _bits(x[:n] ^ y[:n]).mean() / 32
        if sim > best[0]:
            best = (sim, off)
    return best


def same_recording(a: dict, b: dict) -> float:
    """Similarity if a and b are the same recording, else 0. Records hold fp, duration, mix."""
    sim, off = similarity(np.asarray(a["fp"], np.uint32), np.asarray(b["fp"], np.uint32))
    if sim < 0.90 or abs(a["duration"] - b["duration"]) > 4 or abs(off) * ITEM_SECONDS > 4:
        return 0.0
    if a["mix"] and b["mix"] and set(a["mix"].split()) != set(b["mix"].split()):  # "vip vip" is "vip"
        return 0.0
    return sim


def rekordbox_lead(path: Path) -> float:
    """How many seconds later rekordbox's timeline puts a moment than our decoder does. Nothing, except for an MP3."""
    if path.suffix.lower() != ".mp3":
        return 0.0
    from mutagen.mp3 import MP3, BitrateMode

    try:
        info = MP3(path).info
        unknown_mode, lame = info.bitrate_mode == BitrateMode.UNKNOWN, (info.encoder_info or "").startswith("LAME")
    except Exception:
        unknown_mode, lame = False, False
    return (MP3_UNKNOWN_MODE_OFFSET_SECONDS if unknown_mode else MP3_OFFSET_SECONDS) + (LAME_OFFSET_SECONDS if lame else 0)


def start_gap(old: Path, new: Path) -> float | None:
    """How many seconds later the same moment comes in new than in old, for two copies of one recording,
    to the millisecond. None when they cannot be lined up for sure."""
    try:
        begin = min(30.0, sf.info(str(old)).duration / 4)  # past a quiet intro
        a, b = _hits(old, begin), _hits(new, begin)
    except Exception:
        return None
    n = min(len(a), len(b))
    if n < 5000:
        return None
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    size = 1 << (2 * n).bit_length()
    match = np.fft.irfft(np.fft.rfft(b, size) * np.conj(np.fft.rfft(a, size)), size)  # match[lag]: b sits lag ms later
    reach = GAP_REACH_SECONDS * 1000
    lags = np.concatenate([np.arange(0, reach + 1), np.arange(-reach, 0)])
    scores = match[lags]
    best = int(np.argmax(scores))
    if scores[best] / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12) < GAP_SURE:
        return None
    return float(lags[best]) / 1000


def _hits(path: Path, begin: float) -> np.ndarray:
    """How hard the sound comes in, in 1 ms steps, over the stretch that is compared."""
    rate = sf.info(str(path)).samplerate
    data, rate = sf.read(str(path), start=int(begin * rate), frames=int(GAP_LISTEN_SECONDS * rate),
                         always_2d=True, dtype="float32")
    level = np.concatenate([[0.0], np.cumsum(np.abs(data.mean(axis=1)), dtype=np.float64)])
    edges = np.arange(int(len(data) / rate * 1000) + 1) * rate / 1000  # sample position of every millisecond
    loudness = np.diff(np.interp(edges, np.arange(len(level)), level))
    return np.maximum(np.diff(loudness), 0)


def _tag(m, *keys) -> str:
    for key in keys:
        try:
            value = m.get(key)
        except Exception:
            value = None
        if value:
            value = value[0] if isinstance(value, list) else value
            return str(value.text[0] if hasattr(value, "text") else value)
    return ""


def read_tags(path: Path) -> dict:
    info = {"artist": "", "title": "", "duration": 0.0, "bitrate": 0}
    try:
        m = mutagen.File(path)
    except Exception:
        return info
    if m is None:
        return info
    info["duration"] = getattr(m.info, "length", 0.0)
    info["bitrate"] = getattr(m.info, "bitrate", 0) // 1000
    info["artist"] = _tag(m, "TPE1", "artist", "ARTIST")
    info["title"] = _tag(m, "TIT2", "title", "TITLE")
    return info


def file_details(path: Path) -> tuple[int, int, int]:
    """Bitrate in kbps (0 for lossless, as rekordbox shows it), sample rate and bit depth."""
    try:
        info = mutagen.File(path).info
    except Exception:
        return 0, 44100, 16
    lossy = path.suffix.lower() in (".mp3", ".m4a", ".ogg")
    return (getattr(info, "bitrate", 0) // 1000 if lossy else 0, getattr(info, "sample_rate", 44100),
            getattr(info, "bits_per_sample", 16) or 16)


def mix_tag(title: str, filename: str) -> str:
    """The mix words in brackets (Extended, VIP, Dub...), so different mixes never match."""
    text = f"{title} {os.path.splitext(filename)[0]}"
    parts = re.findall(r"\((.*?)\)|\[(.*?)\]", text)
    words = " ".join(p for pair in parts for p in pair if p and MIX_WORDS.search(p))
    words = re.sub(r"\b(original|mix|version|remaster(ed)?)\b", " ", words.lower())
    return re.sub(r"[^a-z0-9]+", " ", words).strip()


def version(title: str, filename: str = "") -> str:
    """Which version a title names: "vip", "audio remix", "radio edit". Empty for the original, which an
    extended or remastered copy counts as. Read from brackets, or after a dash the way Spotify writes it
    ("Cheap Shot - VIP"); a filename only gives its brackets, since its dashes split artist from title."""
    brackets = re.findall(r"\((.*?)\)|\[(.*?)\]", f"{title} {os.path.splitext(filename)[0]}")
    parts = [part for pair in brackets for part in pair if part]
    if " - " in title:
        parts.append(title.rsplit(" - ", 1)[1])
    words = " ".join(p for p in parts if MIX_WORDS.search(p)).lower()
    words = re.sub(r"\b(original|mix|version|remaster(ed)?|extended)\b", " ", words)
    words = " ".join(dict.fromkeys(re.sub(r"[^a-z0-9]+", " ", words).split()))  # named in tag and filename: once
    return words if MIX_WORDS.search(words) else ""


def normalise(text: str) -> str:
    """Lower case, no brackets, no featured artists, no mix suffix after a dash."""
    text = (text or "").lower()
    text = re.sub(r"\(.*?\)|\[.*?\]", " ", text)
    text = re.sub(r"\s-\s.*$", " ", text)
    text = re.sub(r"\b(feat|ft)\b\.?.*", " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def cutoff_khz(path: Path) -> float | None:
    """Highest frequency with real content. Re-encoded files stop early (128 kbps near 16 kHz)."""
    try:
        info = sf.info(str(path))
        rate = info.samplerate
        start = int(min(60, info.duration / 3) * rate)
        data, rate = sf.read(str(path), start=start, frames=rate * 30, always_2d=True, dtype="float32")
    except Exception:
        return None
    x = data.mean(axis=1)
    n = 4096
    frames = len(x) // n
    if frames == 0:
        return None
    spectrum = np.abs(np.fft.rfft(x[: frames * n].reshape(frames, n) * np.hanning(n), axis=1)).mean(axis=0)
    level = 20 * np.log10(spectrum + 1e-12)
    freqs = np.fft.rfftfreq(n, 1 / rate)
    reference = np.median(level[(freqs > 1000) & (freqs < 4000)])
    above = np.where(level > reference - 50)[0]
    return round(freqs[above.max()] / 1000, 1) if len(above) else None
