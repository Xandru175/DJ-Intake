"""Soulseek through slskd, a Soulseek client with no window that the intake drives over a local web API.

slskd is packed into the app. The intake starts it when a run needs it and stops it when the window
closes. Soulseek has no sign-up: it creates an account the first time a new name signs in. So nobody is
asked for one: the app makes up a name and password, keeps them in ACCOUNT, and makes up another if
Soulseek turns that one away. Someone with a name of their own can give it under More.
"""

import atexit
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import paths, system

EXE = system.TOOLS / "slskd" / f"slskd{system.EXE}"
APP_DIR = system.DATA / "slskd"
ACCOUNT = system.DATA / "soulseek.json"  # the name and password the app made up
NAMES_TRIED = 3  # made-up names tried before giving up
PORT = 50310  # web API, on this machine only
API = f"http://127.0.0.1:{PORT}/api/v0"
START_SECONDS = 30  # how long slskd gets to start
SIGN_IN_SECONDS = 30  # how long it gets to sign in to Soulseek
SEARCH_GRACE_SECONDS = 5  # how long past its time a search may run before it is stopped
SEARCH_STOP_SECONDS = 10  # how long a stopped search gets to end

REFUSED = re.compile(r"INVALIDPASS|INVALIDUSERNAME|LoginRejected|login was rejected", re.I)  # in slskd's log

_process: subprocess.Popen | None = None
_signed_in_as: tuple | None = None
_starting = threading.Lock()  # slskd turns away a search started while another is being started


class TurnedAway(RuntimeError):
    """Soulseek was reached, and refused the name and password."""


def start_own() -> None:
    """Start slskd signed in with the app's own made-up name, making it the first time."""
    for tries_left in reversed(range(NAMES_TRIED)):
        account = _own_account()
        try:
            start(account["username"], account["password"])
            return
        except TurnedAway:  # someone has that name, or it has expired: a fresh one costs nothing
            stop()
            ACCOUNT.unlink(missing_ok=True)
            if not tries_left:
                raise


def _own_account() -> dict:
    try:
        account = json.loads(ACCOUNT.read_text(encoding="utf-8"))
        if account["username"] and account["password"]:
            return account
    except (OSError, ValueError, KeyError, TypeError):
        pass
    account = {"username": f"dj{secrets.token_hex(5)}", "password": secrets.token_urlsafe(18)}
    ACCOUNT.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNT.write_text(json.dumps(account), encoding="utf-8")
    return account


def start(username: str, password: str) -> None:
    """Start slskd signed in as username, or keep the one already running with the same sign-in."""
    global _process, _signed_in_as
    signed_in_as = (username, password, paths.ROOT)  # a moved downloads folder needs a restart too
    if _process and _process.poll() is None and _signed_in_as == signed_in_as:
        return
    stop()
    if not EXE.exists():
        raise RuntimeError(f"Part of DJ Intake is missing. {system.GET_AGAIN}")
    for folder in (APP_DIR, paths.COMPLETE, paths.INCOMPLETE):
        folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "APP_DIR": str(APP_DIR), "SLSKD_SLSK_USERNAME": username, "SLSKD_SLSK_PASSWORD": password,
           "SLSKD_DOWNLOADS_DIR": str(paths.COMPLETE), "SLSKD_INCOMPLETE_DIR": str(paths.INCOMPLETE),
           "SLSKD_HTTP_IP_ADDRESS": "127.0.0.1", "SLSKD_HTTP_PORT": str(PORT),
           "SLSKD_NO_HTTPS": "true", "SLSKD_NO_AUTH": "true"}
    log = open(APP_DIR / "slskd.log", "w", encoding="utf-8")
    _process = subprocess.Popen([str(EXE)], env=env, stdout=log, stderr=subprocess.STDOUT,
                                **system.quiet())
    _signed_in_as = signed_in_as
    _wait(lambda: _get("/server") is not None, START_SECONDS, "Soulseek did not start. Details in " + str(log.name))
    if not _wait(lambda: (_get("/server") or {}).get("isLoggedIn") or _turned_away(log.name), SIGN_IN_SECONDS, ""):
        raise RuntimeError("Could not reach Soulseek. Check your internet connection and try again.")
    if not (_get("/server") or {}).get("isLoggedIn"):
        raise TurnedAway("Soulseek did not accept that name and password. Another Soulseek app signed in with the "
                         "same name also blocks it.")


def _turned_away(log: str) -> bool:
    try:
        return bool(REFUSED.search(Path(log).read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return False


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
