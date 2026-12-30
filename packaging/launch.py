"""What the downloaded app starts with. It picks the newest copy of dj_intake and runs it.

The app is two parts. The big one, Python with its packages and the tools, changes rarely. The small one, the
dj_intake folder, changes with every fix, so an update only brings that: it lands in the app data folder
under code/<version>, and is used while it is newer than the copy the app came with. An update that needs
other packages carries another RUNTIME number and is never used here: the whole app is downloaded instead.

    "DJ Intake"                           the app
    "DJ Intake" --module dj_intake.made   one of its modules on its own
"""

import multiprocessing
import os
import re
import runpy
import shutil
import sys
from pathlib import Path

MAC = sys.platform == "darwin"
HERE = Path(sys.executable).resolve().parent
HOME = HERE.parent / "Resources" / "app" if MAC else HERE / "app"  # dj_intake and tools, put there by build.py
DATA = (Path.home() / "Library" / "Application Support" if MAC else Path(os.environ["APPDATA"])) / "DJ-Intake"


def about(folder: Path) -> tuple[tuple[int, ...], str]:
    """The version and the runtime number of the dj_intake in folder."""
    text = (folder / "dj_intake" / "__init__.py").read_text(encoding="utf-8")
    version = re.search(r'VERSION = "([\d.]+)"', text).group(1)
    return tuple(int(part) for part in version.split(".")), re.search(r"RUNTIME = (\d+)", text).group(1)


def newest() -> Path:
    best, (version, runtime) = HOME, about(HOME)
    for folder in (DATA / "code").glob("*"):
        try:
            other, needs = about(folder)
        except (OSError, AttributeError, ValueError):  # half unpacked
            continue
        if needs == runtime and other > version:
            best, version = folder, other
    return best


def main() -> None:
    os.environ["DJ_INTAKE_HOME"] = str(HOME)
    sys.pycache_prefix = str(DATA / "pycache")  # never into the app: on a Mac that breaks its seal
    for name in ("stdout", "stderr"):  # a windowed app has neither, and a module that prints would fail
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    code = newest()
    sys.path.insert(0, str(code))
    multiprocessing.freeze_support()  # a worker of the volume step starts here, and goes no further
    if sys.argv[1:2] == ["--module"]:
        name = sys.argv[2]
        sys.argv = sys.argv[2:]
        try:
            runpy.run_module(name, run_name="__main__", alter_sys=True)
        except Exception as error:  # these work unseen in the background, so no window may come up about them
            from dj_intake import telemetry

            telemetry.exception(error, where=name, wait=True)
            sys.exit(1)
        return
    if code != HOME:
        try:
            import dj_intake.app  # noqa: F401
        except Exception:  # an update that does not even start: drop it, and open the copy the app came with
            shutil.rmtree(code, ignore_errors=True)
            for name in [n for n in sys.modules if n.split(".")[0] == "dj_intake"]:
                del sys.modules[name]
            sys.path[0] = str(HOME)
    from dj_intake import app

    app.main()


if __name__ == "__main__":
    main()
