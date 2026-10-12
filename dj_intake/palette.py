"""Hotcue colours, close to rekordbox 6's hotcue palette (rekordbox picks the nearest of its own)."""

COLOURS = {
    "Green": (40, 226, 20),
    "Aqua": (16, 177, 118),
    "Blue": (48, 90, 255),
    "Purple": (170, 114, 255),
    "Pink": (222, 68, 207),
    "Red": (230, 40, 40),
    "Orange": (224, 100, 27),
    "Yellow": (195, 175, 4),
}

# colour families by what the cue is for, so a deck shows mix-in and mix-out points apart
PALETTES = {"mix-in": ["Green", "Aqua", "Blue", "Purple"], "mix-out": ["Orange", "Red", "Pink", "Yellow"]}
