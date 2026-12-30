"""Opens DJ Intake: its page in a window of its own.

    .venv\\Scripts\\python -m dj_intake.app             the app
    .venv\\Scripts\\python -m dj_intake.app --browser   the same page in the web browser

The page is ui/index.html, served to this computer only and only to whoever has the address with its key.
It calls the methods of Engine named in ACTIONS. Where the computer has no web view for a window of its own
(an old Windows 10 without WebView2), the app opens in the web browser, and ends once that page is closed.
"""

import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import soulseek, system, telemetry
from .engine import ACTIONS, Engine, load_saved, save

PAGE = Path(__file__).with_name("ui") / "index.html"
SIZE = (900, 760)
SMALLEST = (560, 560)
GONE_SECONDS = 90  # in a browser: how long after the page last asked for anything the app ends
WEBVIEW2 = r"Software\{}Microsoft\EdgeUpdate\Clients\{{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}}"  # Microsoft's fixed id


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, engine: Engine):
        super().__init__(("127.0.0.1", 0), Handler)
        self.engine = engine
        self.key = secrets.token_urlsafe(24)
        self.asked = time.monotonic()
        self.address = f"http://127.0.0.1:{self.server_port}"
        self.url = f"{self.address}/?key={self.key}"


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self):
        if self.headers.get("Host") != self.server.address.removeprefix("http://"):
            return self._reply(403, b"")
        if self.path.split("?")[0] != "/":
            return self._reply(404, b"")
        self._reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")  # the page itself holds nothing private

    def do_POST(self):
        if not secrets.compare_digest(self.headers.get("X-Key", ""), self.server.key):
            return self._reply(403, b"")
        self.server.asked = time.monotonic()
        name = self.path.strip("/")
        engine = self.server.engine
        try:
            arguments = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"[]")
            if name == "state":
                answer = engine.state()
            elif name in ACTIONS:
                answer = getattr(engine, name)(*arguments)
            else:
                return self._reply(404, b"")
        except Exception as error:
            telemetry.exception(error, where=name if name in ACTIONS else "page")
            return self._reply(500, json.dumps(str(error)).encode())
        self._reply(200, json.dumps(answer).encode())

    def _reply(self, code: int, body: bytes, kind: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def main() -> None:
    telemetry.catch_crashes()
    engine = Engine()
    server = Server(engine)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if "--serve" in sys.argv:  # for trying the page: prints the address and opens nothing
        print(server.url, flush=True)
        _run_in_browser(engine, server, open_it=False)
    elif "--browser" in sys.argv or not _has_web_view():
        _run_in_browser(engine, server)
    else:
        _run_in_window(engine, server)
    soulseek.stop()
    os._exit(0)  # a run still working in the background must not keep the closed app alive


def _run_in_window(engine: Engine, server: Server) -> None:
    import webview

    width, height = load_saved().get("size", SIZE)
    window = webview.create_window("DJ Intake", server.url, width=width, height=height, min_size=SMALLEST,
                                   background_color="#15171c", text_select=True)
    engine.window, engine.quit = window, window.destroy
    size = [width, height]

    def resized(new_width, new_height):
        size[:] = [int(new_width), int(new_height)]

    window.events.resized += resized
    window.events.closing += lambda: save({"size": size}) if min(size) >= min(SMALLEST) else None
    webview.start(engine.begin)


def _run_in_browser(engine: Engine, server: Server, open_it: bool = True) -> None:
    ended = threading.Event()
    engine.quit = ended.set
    engine.begin()
    if open_it:
        webbrowser.open(server.url)
    while not ended.wait(5):
        if engine.screen != "running" and time.monotonic() - server.asked > GONE_SECONDS:
            return


def _has_web_view() -> bool:
    if system.MAC:
        return True
    import winreg

    for root, middle in ((winreg.HKEY_LOCAL_MACHINE, "WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, ""),
                         (winreg.HKEY_CURRENT_USER, "")):
        try:
            with winreg.OpenKey(root, WEBVIEW2.format(middle)) as key:
                if winreg.QueryValueEx(key, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


if __name__ == "__main__":
    main()
