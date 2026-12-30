"""Hotcues from rules: each rule names an event, how many bars before or after it, a slot and a colour.

Rules are edited under More. Events are found by the modules in dj_intake/events.
"""

import json

from . import Context, Setting, Step
from .. import events, palette

SLOTS = "ABCDEFGH"
NEXT_FREE = "Next free"
DEFAULT_RULES = [{"event": "drop", "bars": 16, "when": "before", "slot": "A", "colour": "Green"}]


class Hotcues(Step):
    id = "hotcue"
    title = "Hotcues"
    description = "Places hotcues by your rules, such as 16 bars before the drop on A in green."
    order = 70
    working = "Placing hotcues"
    needs = "beatgrid"  # cues sit on the bars of our grid
    settings = [Setting("rules", "Hotcues", json.dumps(DEFAULT_RULES), kind="rules")]

    def run(self, ctx: Context, values: dict) -> None:
        rules = json.loads(values["rules"] or "[]")
        if not rules:
            return
        known = {e.id: e for e in events.discover()}
        for track in ctx.each(ctx.tracks):
            grid = track.tags.get("grid")
            if track.skip or not grid:
                continue
            try:
                bars = events.Bars(track.path, grid["bpm"], grid["start"])
            except Exception as error:
                ctx.log(f"No hotcues ({error}): {track.path.name}")
                continue
            cues, missing = place(bars, rules, ctx.genre, known)
            track.tags["cues"] = cues
            placed = ", ".join(f"{SLOTS[c['slot']]} {c['name']}" for c in track.tags["cues"])
            note = f", not found: {', '.join(missing)}" if missing else ""
            ctx.log(f"Hotcues {placed or 'none'}{note}: {track.path.name}")


def place(bars: events.Bars, rules: list[dict], genre, known: dict, taken: set[int] = frozenset()
          ) -> tuple[list[dict], list[str]]:
    """The cues the rules put on one track, and what was not placed and why. Slots in taken
    (0 is A) already hold a hotcue: a rule asking for one is not placed, "next free" skips them."""
    found = {}
    cues, missing = [], []
    for rule in rules:
        event = known.get(rule["event"])
        if event is None:
            continue
        if event.id not in found:
            found[event.id] = event.find(bars, genre)
        if not found[event.id]:
            missing.append(event.name)
            continue
        first = found[event.id][0]
        shift = {"before": -1, "after": 1}.get(rule["when"], 0) * int(rule["bars"])
        start = bars.time(first.bar + shift)
        if start < 0:
            missing.append(f"{event.name} (cue would be before the track starts)")
            continue
        name = event.name if not shift else f"{abs(shift)} bars {rule['when']} {event.name}"
        if rule["slot"] in SLOTS and SLOTS.index(rule["slot"]) in taken:
            missing.append(f"{name} (hotcue {rule['slot']} already set)")
            continue
        cues.append({"slot": rule["slot"], "start": start, "colour": palette.COLOURS[rule["colour"]],
                     "colour_name": rule["colour"],
                     "name": name, "confidence": first.confidence})
    return _assign_slots(cues, taken), missing


def _assign_slots(cues: list[dict], taken: set[int] = frozenset()) -> list[dict]:
    """Fixed slots first; "next free" ones, and a second rule asking for a taken slot, fill the gaps from A."""
    used, placed, waiting = set(taken), [], []
    for cue in cues:
        slot = SLOTS.index(cue["slot"]) if cue["slot"] in SLOTS else None
        if slot is None or slot in used:
            waiting.append(cue)
        else:
            used.add(slot)
            placed.append({**cue, "slot": slot})
    free = (i for i in range(len(SLOTS)) if i not in used)
    for cue in waiting:
        slot = next(free, None)
        if slot is not None:
            placed.append({**cue, "slot": slot})
    return sorted(placed, key=lambda c: c["slot"])
