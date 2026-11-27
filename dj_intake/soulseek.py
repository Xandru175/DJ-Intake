"""Soulseek through slskd, a Soulseek client with no window that the intake drives over a local web API.

Setup.bat puts slskd in tools\\slskd. The intake starts it when a run needs it, signed in with the
name and password from the guide, and stops it when the window closes. Soulseek creates the
account the first time a new name signs in.
"""

import atexit
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import paths

EXE = Path(__file__).resolve().parent.parent / "tools" / "slskd" / "slskd.exe"
APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "slskd"
PORT = 50310  # web API, on this machine only
API = f"http://127.0.0.1:{PORT}/api/v0"
START_SECONDS = 30  # how long slskd gets to start
SIGN_IN_SECONDS = 30  # how long it gets to sign in to Soulseek
SEARCH_GRACE_SECONDS = 5  # how long past its time a search may run before it is stopped
SEARCH_STOP_SECONDS = 10  # how long a stopped search gets to end
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL_PRIORITY = 0x00004000

_process: subprocess.Popen | None = None
_signed_in_as: tuple | None = None
_starting = threading.Lock()  # slskd turns away a search started while another is being started


def start(username: str, password: str) -> None:
    """Start slskd signed in as username, or keep the one already running with the same sign-in."""
    global _process, _signed_in_as
    signed_in_as = (username, password, paths.ROOT)  # a moved downloads folder needs a restart too
    if _process and _process.poll() is None and _signed_in_as == signed_in_as:
        return
    stop()
    if not EXE.exists():
        raise RuntimeError("Soulseek is not installed. Run Setup.bat again.")
    for folder in (APP_DIR, paths.COMPLETE, paths.INCOMPLETE):
        folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "APP_DIR": str(APP_DIR), "SLSKD_SLSK_USERNAME": username, "SLSKD_SLSK_PASSWORD": password,
           "SLSKD_DOWNLOADS_DIR": str(paths.COMPLETE), "SLSKD_INCOMPLETE_DIR": str(paths.INCOMPLETE),
           "SLSKD_HTTP_IP_ADDRESS": "127.0.0.1", "SLSKD_HTTP_PORT": str(PORT),
           "SLSKD_NO_HTTPS": "true", "SLSKD_NO_AUTH": "true"}
    log = open(APP_DIR / "slskd.log", "w", encoding="utf-8")
    _process = subprocess.Popen([str(EXE)], env=env, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY)
    _signed_in_as = signed_in_as
    _wait(lambda: _get("/server") is not None, START_SECONDS, "Soulseek did not start. Details in " + str(log.name))
    _wait(lambda: (_get("/server") or {}).get("isLoggedIn"), SIGN_IN_SECONDS,
          "Could not sign in to Soulseek. If the name is new, someone may already have it: try another name. "
          "Nicotine+ or another Soulseek app signed in with the same name also blocks it: close it.")


def stop() -> None:
    global _process, _signed_in_as
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(10)
        except subprocess.TimeoutExpired:
            _process.kill()
    _process = _signed_in_as = None


atexit.register(stop)


def search(text: str, seconds: int) -> list[dict]:
    """Every response to a network search: who has it, how busy they are, and their matching files."""
    with _starting:
        started = _send("POST", "/searches", {"searchText": text, "searchTimeout": seconds * 1000})
    if not started:
        return []
    path = f"/searches/{started['id']}"

    def ended() -> bool:
        return "Completed" in ((_get(path) or {}).get("state") or "")

    # slskd restarts its timeout with every answer, so a search for a popular artist runs on and on.
    # Its answers can only be read once it has ended, so it is stopped, never read or deleted mid-flight.
    if not _wait(ended, seconds + SEARCH_GRACE_SECONDS, ""):
        _send("PUT", path)
        _wait(ended, SEARCH_STOP_SECONDS, "")
    responses = _get(path + "/responses") or []
    _send("DELETE", path)
    return responses


def download(username: str, filename: str, size: int) -> None:
    _send("POST", f"/transfers/downloads/{urllib.parse.quote(username, safe='')}",
          [{"filename": filename, "size": size}])


def downloads() -> dict[tuple[str, str], dict]:
    """Every download slskd knows about, by (username, remote filename)."""
    found = {}
    for user in _get("/transfers/downloads") or []:
        for directory in user.get("directories", []):
            for transfer in directory.get("files", []):
                found[(user["username"], transfer["filename"])] = transfer
    return found


def cancel(username: str, transfer_id: str) -> None:
    _send("DELETE", f"/transfers/downloads/{urllib.parse.quote(username, safe='')}/{transfer_id}?remove=true")


def _get(path: str):
    return _send("GET", path)


def _send(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(API + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            text = response.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return None
    return json.loads(text) if text.strip() else {}


def _wait(ready, seconds: float, failure: str) -> bool:
    """True once ready. If it never is: an error when failure is given, else False."""
    end = time.time() + seconds
    while time.time() < end:
        if ready():
            return True
        if _process and _process.poll() is not None:
            break
        time.sleep(1)
    if failure:
        raise RuntimeError(failure)
    return False
