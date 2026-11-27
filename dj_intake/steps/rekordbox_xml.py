"""Rekordbox XML: the file rekordbox 6 imports tracks, grids, cues and playlists from.

Every track the intake accepts stays in the XML under a DJ Intake folder, so a missed import
is never lost. Tracks go in the playlist named on the guide's rekordbox playlist page, with the playlist's tracks
you already have, or in one playlist per day when no name is given. Grids and cues come from the
beatgrid and hotcue steps through track.tags["grid"] and track.tags["cues"].
"""

import json
import os
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from . import Context, Step
from .. import audio, paths

STATE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "rekordbox_tracks.json"


class RekordboxXml(Step):
    id = "rekordbox"
    title = "Rekordbox XML"
    description = "Writes the XML that rekordbox imports: the named playlist or one per day, with grids and cues."
    order = 90
    optional = False

    def run(self, ctx: Context, values: dict) -> None:
        state = _load()
        playlist = ctx.shared.get("playlist") or time.strftime("%Y-%m-%d")
        entries = state["playlists"].setdefault(playlist, [])
        added = 0
        for track in ctx.tracks:
            if track.skip:
                continue
            tags = audio.read_tags(track.path)
            state["tracks"][str(track.path)] = {
                "artist": tags["artist"], "title": tags["title"] or track.path.stem,
                "duration": round(tags["duration"]), "grid": track.tags.get("grid"),
                "cues": track.tags.get("cues", []), "genre": track.tags.get("genre", ""),
            }
            if track.carry is not None:  # your own rekordbox track on a better file: its gain stays yours
                state["tracks"][str(track.path)]["owned"] = True
            if str(track.path) not in entries:
                entries.append(str(track.path))
            added += 1
        owned = 0
        for path in ctx.existing():
            if path not in state["tracks"] and Path(path).exists():
                tags = audio.read_tags(Path(path))
                state["tracks"][path] = {"artist": tags["artist"], "title": tags["title"] or Path(path).stem,
                                         "duration": round(tags["duration"]), "grid": None, "cues": [], "genre": "",
                                         "owned": True}  # yours already: listed, never changed
            if path in state["tracks"] and path not in entries:
                entries.append(path)
                owned += 1
        # files deleted or moved since an earlier run drop out
        state["tracks"] = {p: t for p, t in state["tracks"].items() if Path(p).exists()}
        state["playlists"] = {d: [p for p in ps if p in state["tracks"]] for d, ps in state["playlists"].items()}
        state["playlists"] = {d: ps for d, ps in state["playlists"].items() if ps}
        _save(state)
        output = paths.XML
        output.parent.mkdir(parents=True, exist_ok=True)
        _write(state, output)
        ctx.log(f"Added {added} new and {owned} owned tracks to playlist DJ Intake / {playlist} in {output}")


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"tracks": {}, "playlists": {}}


def _save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def location(path: str) -> str:
    return "file://localhost/" + urllib.parse.quote(Path(path).as_posix(), safe="/:")


def _write(state: dict, output: Path) -> None:
    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(root, "PRODUCT", Name="DJ-Intake", Version="1", Company="")
    collection = ET.SubElement(root, "COLLECTION", Entries=str(len(state["tracks"])))
    ids = {}
    for n, (path, track) in enumerate(state["tracks"].items(), 1):
        ids[path] = str(n)
        attrs = {"TrackID": str(n), "Name": track["title"], "Artist": track["artist"],
                 "Genre": track.get("genre", ""), "TotalTime": str(track["duration"]),
                 "Location": location(path)}
        grid = track.get("grid")
        if grid:
            attrs["AverageBpm"] = f"{grid['bpm']:.2f}"
        element = ET.SubElement(collection, "TRACK", attrs)
        if grid:
            ET.SubElement(element, "TEMPO", Inizio=f"{grid['start']:.3f}", Bpm=f"{grid['bpm']:.2f}",
                          Metro="4/4", Battito="1")
        for cue in track.get("cues", []):
            red, green, blue = cue.get("colour", (40, 226, 20))
            ET.SubElement(element, "POSITION_MARK", Name=cue.get("name", ""), Type="0",
                          Start=f"{cue['start']:.3f}", Num=str(cue["slot"]),
                          Red=str(red), Green=str(green), Blue=str(blue))
    playlists = ET.SubElement(root, "PLAYLISTS")
    top = ET.SubElement(playlists, "NODE", Type="0", Name="ROOT", Count="1")
    folder = ET.SubElement(top, "NODE", Type="0", Name="DJ Intake", Count=str(len(state["playlists"])))
    for name, paths in sorted(state["playlists"].items()):
        node = ET.SubElement(folder, "NODE", Name=name, Type="1", KeyType="0", Entries=str(len(paths)))
        for path in paths:
            ET.SubElement(node, "TRACK", Key=ids[path])
    ET.indent(root)
    ET.ElementTree(root).write(output, encoding="UTF-8", xml_declaration=True)
