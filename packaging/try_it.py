"""Tries the finished download the way a friend would: installs it, runs its checks, opens it and takes a picture.

    python packaging/try_it.py packaging/out/DJ-Intake-Windows.exe

For the release workflow's machines only: it installs the app on the computer it runs on. What it saw lands in
packaging/out/tried. It fails unless every check passes and the app's window is up and answering.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

MAC = sys.platform == "darwin"
OPEN = ["open", "--env", "DJ_INTAKE_NO_REPORTS=1", "/Applications/DJ Intake.app"]
TRIED = Path(__file__).resolve().parent / "out" / "tried"


def install(download: Path) -> Path:
    """The installed program."""
    if MAC:
        subprocess.run(["hdiutil", "attach", str(download), "-nobrowse", "-mountpoint", "/tmp/dj"], check=True)
        shutil.rmtree("/Applications/DJ Intake.app", ignore_errors=True)
        subprocess.run(["cp", "-R", "/tmp/dj/DJ Intake.app", "/Applications/"], check=True)
        subprocess.run(["hdiutil", "detach", "/tmp/dj"], check=True)
        return Path("/Applications/DJ Intake.app/Contents/MacOS/DJ Intake")
    subprocess.run([str(download), "/VERYSILENT", "/SUPPRESSMSGBOXES", f"/LOG={TRIED / 'install.log'}"], check=True)
    time.sleep(5)  # the installer opens the app itself, as it does for a friend
    assert running(), "the installer did not open the app"
    subprocess.run(["taskkill", "/F", "/IM", "DJ Intake.exe"], check=True)
    return Path(os.environ["LOCALAPPDATA"]) / "Programs" / "DJ Intake" / "DJ Intake.exe"


def running() -> bool:
    if MAC:
        return subprocess.run(["pgrep", "-f", "DJ Intake.app/Contents/MacOS"], capture_output=True).returncode == 0
    return "DJ Intake.exe" in subprocess.run(["tasklist"], capture_output=True, text=True).stdout


def picture(name: str) -> None:
    target = TRIED / name
    if MAC:
        subprocess.run(["screencapture", "-x", str(target)])
    else:
        from PIL import ImageGrab

        ImageGrab.grab().save(target)


def main() -> None:
    TRIED.mkdir(parents=True, exist_ok=True)
    program = install(Path(sys.argv[1]).resolve())
    result = TRIED / "checks.txt"
    code = subprocess.run([str(program), "--module", "dj_intake.check", str(result)], timeout=600).returncode
    print(result.read_text(encoding="utf-8") if result.exists() else "The checks did not run", flush=True)
    subprocess.Popen(OPEN if MAC else [str(program)])
    time.sleep(25)
    up = running()
    picture("first page.png")
    if MAC:
        seal = subprocess.run(["codesign", "--verify", "--deep", "--strict", "/Applications/DJ Intake.app"],
                              capture_output=True, text=True)
        print("seal after running:", seal.stderr or "whole")
        code = code or seal.returncode
        subprocess.run(["pkill", "-f", "DJ Intake.app/Contents/MacOS"])
        # what a friend meets: the same app with the mark a browser puts on a download
        subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;00000000;Safari;", "/Applications/DJ Intake.app"])
        subprocess.Popen(OPEN)
        time.sleep(12)
        picture("first open of a download.png")
        assessed = subprocess.run(["spctl", "-a", "-vv", "/Applications/DJ Intake.app"], capture_output=True, text=True)
        print("spctl:", assessed.stderr.strip())
    if not up:
        print("The app is not running 25 seconds after it was opened")
    sys.exit(code or not up)


if __name__ == "__main__":
    main()
