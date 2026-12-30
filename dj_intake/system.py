"""Everything that differs between Windows and macOS, so the rest of the app never asks which it is on.

Windows keeps app data in %APPDATA% and names drives by letter (D:/Music). macOS keeps it in
~/Library/Application Support and mounts drives under /Volumes (/Volumes/SSD/Music).
"""

import os
import subprocess
import sys
from pathlib import Path

MAC = sys.platform == "darwin"

if MAC:
    APP_SUPPORT = Path.home() / "Library" / "Application Support"
else:
    APP_SUPPORT = Path(os.environ.get("APPDATA", Path.home()))
DATA = APP_SUPPORT / "DJ-Intake"  # settings, caches and backups; kept across updates
PIONEER = APP_SUPPORT / "Pioneer"  # rekordbox's own settings folder
PACKAGED = "DJ_INTAKE_HOME" in os.environ  # the app people download; its launcher sets this. Not set: run from source
HOME = Path(os.environ.get("DJ_INTAKE_HOME") or Path(__file__).resolve().parent.parent)  # the folder that holds tools
TOOLS = HOME / "tools"  # fpcalc, slskd and the beat model: packed into the app, or fetched by setup
GET_AGAIN = "Download DJ Intake again." if PACKAGED else f"Run {'Setup.command' if MAC else 'Setup.bat'} again."
EXE = "" if MAC else ".exe"

_BELOW_NORMAL_PRIORITY = 0x00004000
_CREATE_NO_WINDOW = 0x08000000  # the Windows app has no console, so each tool would open its own window


def quiet(low_priority: bool = True) -> dict:
    """subprocess arguments for a helper tool: no window of its own, and below normal priority."""
    if MAC:
        return {"preexec_fn": (lambda: os.nice(10))} if low_priority else {}
    return {"creationflags": _CREATE_NO_WINDOW | (_BELOW_NORMAL_PRIORITY if low_priority else 0)}


def module(name: str) -> list[str]:
    """The command that runs one of the app's modules in its own process, with no console window."""
    if PACKAGED:  # there is no Python to call, so the app's own program runs it: see packaging/launch.py
        return [sys.executable, "--module", name]
    return [str(_windowless_python()), "-m", name]


def open_path(target: Path | str) -> None:
    """Opens a folder, a program or a web page the way a double-click would."""
    if MAC:
        subprocess.Popen(["open", str(target)])
    else:
        os.startfile(str(target))


def _windowless_python() -> Path:
    """The Python that runs without a console window: pythonw on Windows, plain python on macOS."""
    python = Path(sys.executable)
    quiet_python = python.with_name("pythonw.exe")
    return quiet_python if not MAC and quiet_python.exists() else python


def running(app: str) -> bool:
    """Whether a program is open: the name without .exe, such as "rekordbox"."""
    if MAC:
        return subprocess.run(["pgrep", "-xi", app], capture_output=True).returncode == 0
    result = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {app}.exe", "/NH"],
                            capture_output=True, text=True, **quiet(False))
    return f"{app}.exe" in result.stdout.lower()


def lock(file) -> bool:
    """Hold a lock on an open file until it closes, so only one copy of a job runs. False if taken."""
    try:
        if MAC:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    return True


def split_volume(path: str | Path) -> tuple[str, str]:
    """A path's drive and the rest: ("D:", "/Music/a.flac") on Windows, ("/Volumes/SSD", "/Music/a.flac")
    on macOS. A path on the main disk has "" as its macOS volume. The rest keeps its case and uses /."""
    text = str(path).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        return text[:2].upper(), text[2:]
    parts = text.split("/")
    if len(parts) > 2 and parts[1] == "Volumes":
        return "/".join(parts[:3]), "/" + "/".join(parts[3:])
    return "", text


def drives() -> list[Path]:
    """The root of every drive other than the main one: D:/ to Z:/ on Windows, /Volumes/* on macOS."""
    if MAC:
        root = Path("/Volumes")
        try:  # the main disk shows here too, as a link back to /
            return [v for v in root.iterdir() if v.is_dir() and not (v.is_symlink() and v.resolve() == Path("/"))]
        except OSError:
            return []
    home = split_volume(Path.home())[0]
    return [Path(f"{letter}:/") for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if f"{letter}:" != home]

