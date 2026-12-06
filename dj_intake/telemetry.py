"""Anonymous usage reports, sent to PostHog so the app can be improved.

Each install gets a random ID the first time it runs. Reports carry that ID, the app version, which
steps ran and how long they took, crash details and drop-finder measurements. They never carry track
names, playlists, the Soulseek name or file paths: error messages and stack frames are scrubbed of
anything quoted and of folders. PostHog reads a rough location from the internet address.

Sending never slows or stops the app. A report that cannot be sent waits in a file and goes with the
next one.
"""

import json
import platform
import re
import sys
import threading
import traceback
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import VERSION, paths

KEY = "phc_v5AvRsYArwpMbe3GdrECMgraWVJMoZ2HeHE6yhxiGG47"  # the PostHog project key: public by design, it can only send reports, never read them
HOST = "https://eu.i.posthog.com"
FOLDER = paths.SETTINGS.parent
INSTALL = FOLDER / "install.json"
WAITING = FOLDER / "reports-waiting.jsonl"
WAITING_MAX = 500  # oldest reports beyond this are dropped, so an install that never gets online stays small
APP_FOLDER = Path(__file__).resolve().parent.parent
_lock = threading.Lock()


def install_id() -> str:
    try:
        return json.loads(INSTALL.read_text(encoding="utf-8"))["id"]
    except (OSError, ValueError, KeyError):
        new = str(uuid.uuid4())
        try:
            FOLDER.mkdir(parents=True, exist_ok=True)
            INSTALL.write_text(json.dumps({"id": new}), encoding="utf-8")
        except OSError:
            pass
        return new


def send(event: str, properties: dict | None = None, wait: bool = False) -> None:
    """Send one report, in the background unless wait (for a short-lived process that would exit first)."""
    if not KEY:
        return
    report = {
        "event": event,
        "distinct_id": install_id(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "properties": {"version": VERSION, "from_git": (APP_FOLDER / ".git").exists(),
                       "$lib": "dj-intake", **(properties or {})},
    }
    if wait:
        _deliver(report)
    else:
        threading.Thread(target=_deliver, args=(report,)).start()


def _deliver(report: dict) -> None:
    with _lock:
        batch = _waiting() + [report]
        try:
            body = json.dumps({"api_key": KEY, "batch": batch}).encode("utf-8")
            request = urllib.request.Request(f"{HOST}/batch/", data=body,
                                             headers={"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=15).close()
            batch = []
        except Exception:  # offline or PostHog down: keep them for next time
            batch = batch[-WAITING_MAX:]
        try:
            WAITING.write_text("".join(json.dumps(r) + "\n" for r in batch), encoding="utf-8")
        except OSError:
            pass


def _waiting() -> list[dict]:
    try:
        return [json.loads(line) for line in WAITING.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        return []


def opened() -> None:
    """One report per launch: counts installs and who is on which version."""
    about = {"windows": platform.release(), "windows_build": platform.version(),
             "python": platform.python_version()}
    send("app_opened", {**about, "$set": {**about, "version": VERSION}})


# ----- crashes


def scrub(text: str) -> str:
    """Text with anything quoted and any folder path taken out: those are where track names and user names sit."""
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "'...'", text)
    text = re.sub(r"(?:[A-Za-z]:)?[\\/][^\s:,;]*", "<path>", text)
    return text[:300]


def _frame_file(filename: str) -> str:
    """The file's path inside the app (dj_intake/steps/tags.py), or only its name for Python's own files."""
    parts = Path(filename).parts
    if "dj_intake" in parts:
        return "/".join(parts[parts.index("dj_intake"):])
    return Path(filename).name


def exception(error: BaseException, where: str = "", wait: bool = False, **properties) -> None:
    """Report an error in PostHog's error-tracking shape, scrubbed."""
    frames = [{"filename": _frame_file(f.filename), "function": f.name, "lineno": f.lineno,
               "in_app": "dj_intake" in Path(f.filename).parts, "platform": "python"}
              for f in traceback.extract_tb(error.__traceback__)]
    kind, message = type(error).__name__, scrub(str(error))
    send("$exception", {
        "$exception_list": [{"type": kind, "value": message, "mechanism": {"handled": bool(where), "type": "generic"},
                             "stacktrace": {"type": "raw", "frames": frames}}],
        "$exception_type": kind, "$exception_message": message, "where": where, **properties}, wait=wait)


def catch_crashes(root=None) -> None:
    """Report every uncaught error: the main thread, background threads and the window's own callbacks."""
    previous = sys.excepthook

    def main_thread(kind, error, tb):
        exception(error.with_traceback(tb), wait=True)  # the process ends straight after
        previous(kind, error, tb)

    def other_thread(args):
        if args.exc_value is not None:
            exception(args.exc_value.with_traceback(args.exc_traceback))

    sys.excepthook = main_thread
    threading.excepthook = other_thread
    if root is not None:
        def window(kind, error, tb):
            exception(error.with_traceback(tb))
            traceback.print_exception(kind, error, tb)

        root.report_callback_exception = window
