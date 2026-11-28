"""Lower rekordbox's auto gain on intake tracks, once each, tracks you already had in the playlist included.

Rekordbox 6 keeps each track's auto gain in master.db (djmdMixerParam), written
when it analyses the track. This step runs after you have imported the XML and
rekordbox has analysed the tracks, so it works on tracks from earlier runs.
Rekordbox must be closed. The database is backed up before every write.
"""

import json
import os
from pathlib import Path

from . import Context, Setting, Step
from .. import rekordbox
from .rekordbox_xml import STATE as XML_STATE

APP = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake"
DONE = APP / "trim_adjusted.json"


class AdjustTrim(Step):
    id = "adjust_trim"
    title = "Adjust trim"
    description = "Changes rekordbox's auto gain on imported intake tracks, once each. Rekordbox must be closed."
    order = 95
    question = "Change rekordbox's auto gain on the new tracks?"
    default_on = False
    settings = [
        Setting("amount", "Change by", -3.0, "dB"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        if not rekordbox.closed(ctx.ask):
            ctx.log("Rekordbox stayed open, trim not adjusted. It is adjusted on the next run.")
            return
        database = rekordbox.db_path()
        amount = float(values["amount"])
        done = _load(DONE, [])
        # every track the intake has put in a playlist, tracks you already had included
        wanted = {Path(p).as_posix() for p in _load(XML_STATE, {"tracks": {}})["tracks"]} - set(done)
        if not wanted:
            ctx.log("No imported intake tracks waiting for a trim change")
            return

        from pyrekordbox import Rekordbox6Database  # slow import, only when needed

        rekordbox.backup(database)
        db = Rekordbox6Database(path=str(database))
        changed = []
        for content in db.get_content().all():
            path = rekordbox.local_path(content.FolderPath or "", database).as_posix()
            if path in wanted and content.MixerParams:
                for mixer in content.MixerParams:
                    mixer.Gain = mixer.Gain + amount
                changed.append(path)
        if changed:
            db.commit()
        db.close()
        _save(DONE, done + changed)
        waiting = len(wanted) - len(changed)
        ctx.log(f"Trim changed by {amount:+g} dB on {len(changed)} tracks"
                + (f", {waiting} not imported or analysed yet" if waiting else ""))


def _load(path: Path, empty):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def _save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
