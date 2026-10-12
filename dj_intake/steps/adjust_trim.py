"""Lower rekordbox's auto gain on intake tracks, once each.

Rekordbox 6 keeps each track's auto gain in master.db (djmdMixerParam), written
when it analyses the track. This step runs after you have imported the XML and
rekordbox has analysed the tracks, so it works on tracks from earlier runs.
Rekordbox must be closed. The database is backed up before every write.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import Context, Setting, Step
from .. import audio, rekordbox
from .rekordbox_xml import STATE as XML_STATE

APP = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake"
DONE = APP / "trim_adjusted.json"
BACKUPS = APP / "backups"
KEEP_BACKUPS = 10


class AdjustTrim(Step):
    id = "adjust_trim"
    title = "Adjust trim"
    description = "Changes rekordbox's auto gain on imported intake tracks, once each. Rekordbox must be closed."
    order = 95
    default_on = False
    settings = [
        Setting("amount", "Change by", -3.0, "dB"),
    ]

    def run(self, ctx: Context, values: dict) -> None:
        if _rekordbox_running():
            ctx.log("Rekordbox is open, trim not adjusted. Close it and press Run again.")
            return
        database = rekordbox.db_path()
        amount = float(values["amount"])
        done = _load(DONE, [])
        wanted = {Path(p).as_posix() for p in _load(XML_STATE, {"tracks": {}})["tracks"]} - set(done)
        if not wanted:
            ctx.log("No imported intake tracks waiting for a trim change")
            return

        from pyrekordbox import Rekordbox6Database  # slow import, only when needed

        _backup(database)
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


def _rekordbox_running() -> bool:
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rekordbox.exe", "/NH"],
                            capture_output=True, text=True, creationflags=audio.CREATE_NO_WINDOW)
    return "rekordbox.exe" in result.stdout.lower()


def _backup(database: Path) -> None:
    BACKUPS.mkdir(parents=True, exist_ok=True)
    shutil.copy2(database, BACKUPS / f"master-{time.strftime('%Y%m%d-%H%M%S')}.db")
    for old in sorted(BACKUPS.glob("master-*.db"))[:-KEEP_BACKUPS]:
        old.unlink()


def _load(path: Path, empty):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty


def _save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
