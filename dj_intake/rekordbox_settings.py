"""Rekordbox preferences the intake relies on. Run by setup.

Only the named lines in rekordbox's settings file change; everything else is left as it is.
Rekordbox must be closed, or it writes its old values back on exit.
"""

import re
from pathlib import Path

from . import rekordbox, system

SETTINGS = system.PIONEER / "rekordbox6" / "rekordbox3.settings"
WANTED = {"enableKeyAnalysis": "1"}  # key detection on, so analysed tracks get a key


def apply(path: Path = SETTINGS) -> str:
    if not path.exists():
        return f"Rekordbox 6 settings not found: open rekordbox once, close it and run {system.SETUP} again."
    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    for name, value in WANTED.items():
        line = f'<VALUE name="{name}" val="{value}"/>'
        text, found = re.subn(rf'<VALUE name="{name}" val="[^"]*"\s*/>', line, text)
        if not found:
            text = text.replace("</PROPERTIES>", f"  {line}{newline}</PROPERTIES>", 1)
    path.write_bytes(text.encode("utf-8"))
    return "Rekordbox key detection is on"


if __name__ == "__main__":
    if rekordbox.running():
        print(f"Rekordbox is open: close it and run {system.SETUP} again to switch on its key detection.")
    else:
        print(apply())
