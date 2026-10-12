"""Point Nicotine+ at the Soulseek folders. Run by Setup.bat.

Only the two folder lines in Nicotine+'s settings file change; everything else is
left as it is. Nicotine+ must be closed, or it writes its old values back on exit.
"""

import os
import re
import subprocess
from pathlib import Path

from . import paths

CONFIG = Path(os.environ.get("APPDATA", Path.home())) / "nicotine" / "config" / "config"
PROCESS = "Nicotine+.exe"


def running() -> bool:
    result = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {PROCESS}", "/NH"], capture_output=True, text=True)
    return PROCESS.lower() in result.stdout.lower()


def set_folders(config: Path = CONFIG) -> str:
    wanted = {"downloaddir": str(paths.COMPLETE), "incompletedir": str(paths.INCOMPLETE)}
    lines = config.read_text(encoding="utf-8").splitlines() if config.exists() else []
    start = next((i for i, line in enumerate(lines) if line.strip() == "[transfers]"), None)
    if start is None:
        lines += ["", "[transfers]"] + [f"{key} = {value}" for key, value in wanted.items()]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("[")), len(lines))
        for key, value in wanted.items():
            found = next((i for i in range(start + 1, end) if re.match(rf"{key}\s*=", lines[i])), None)
            if found is None:
                lines.insert(start + 1, f"{key} = {value}")
                end += 1
            else:
                lines[found] = f"{key} = {value}"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("\n".join(lines).lstrip("\n") + "\n", encoding="utf-8")
    return f"Nicotine+ downloads to {paths.COMPLETE}, incomplete files in {paths.INCOMPLETE}"


if __name__ == "__main__":
    if running():
        print("Nicotine+ is open: close it and run Setup.bat again to set its folders.")
    else:
        print(set_folders())
