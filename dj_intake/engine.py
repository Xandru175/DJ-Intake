"""Everything the window shows and does, without the window: the remembered answers, the run and its questions.

The page (ui/index.html) asks for state() a few times a second and draws it. What the user does comes in as
a call to one of the methods named in ACTIONS. The run works on its own thread; a question it has waits in
`question` until the page answers it.

Answers are kept in settings.json, one entry per step: {"enabled", each setting, "by_genre"}.
"""

import json
import subprocess
import threading
import time
import webbrowser
from collections import Counter
from pathlib import Path

from . import VERSION, events, genres, palette, paths, rekordbox, rekordbox_settings, sources, system, telemetry, update
from .steps import Context, Step, discover
from .steps.download import NOT_FOUND
from .steps.hotcues import NEXT_FREE, SLOTS

INTAKE = "intake"  # the job that brings a playlist in; the other jobs are standalone step ids
UNFINISHED = system.DATA / "unfinished.json"  # tracks that get their volume and grid once rekordbox has analysed them
REKORDBOX_ORDER = 92  # the steps from here on write to rekordbox; finishing runs only those
DOWNLOAD_PAGE = "https://xandru175.github.io/DJ-Intake/"
WATCH_SECONDS = 2  # how often it looks whether rekordbox was closed
ACTIONS = ("set_value", "set_tick", "set_genre", "set_work_folder", "read_link", "start", "answer", "home",
           "finish_now", "open_rekordbox", "open_folder", "install_update", "browse", "page_error")


def load_saved() -> dict:
    try:
        return json.loads(paths.SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    """Merge data into the saved settings, so saving one part never drops another."""
    merged = {**load_saved(), **data}
    paths.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    paths.SETTINGS.write_text(json.dumps(merged, indent=2), encoding="utf-8")


class Engine:
    def __init__(self):
        self.window = None  # the app's own window, for its file picker; None in a browser
        self.quit = lambda: None  # closes the app, for an update; set by app.py
        self.steps = discover()
        self.by_id = {step.id: step for step in self.steps}
        self.genres = genres.discover()
        self.saved = load_saved()
        self.playlists: list[str] = []
        self.has_rekordbox: bool | None = None  # None until looked for
        self.newer: dict | None = None  # a newer release on GitHub
        self.updating = ""  # "yes" while an update downloads, else why the last one failed
        self.screen = "home"  # home, running or done
        self.question: dict | None = None
        self._answered = threading.Event()
        self._answer = None
        self._clear_run()

    def begin(self) -> None:
        """The slow looks around at start, so the window is up at once."""
        telemetry.opened()
        threading.Thread(target=self._look_for_rekordbox, daemon=True).start()
        threading.Thread(target=self._look_for_update, daemon=True).start()

    def _look_for_rekordbox(self) -> None:
        self.has_rekordbox = rekordbox.installed()
        if not self.has_rekordbox:
            return
        for name in ("dj_intake.drop_data", "dj_intake.made"):
            try:
                subprocess.Popen(system.module(name), cwd=system.HOME, **system.quiet(),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        try:
            self.playlists = rekordbox.playlists()
        except Exception as error:  # typing a name still works
            telemetry.exception(error, where="playlists")
        self._key_detection()
        files = _load_unfinished()
        if files and self.screen == "home":
            self._wait_for_analysis(files)

    def _key_detection(self) -> None:
        """Switches on rekordbox's key detection, once: after that it is the user's to change."""
        if self.saved.get("key_detection_set") or rekordbox.running():
            return
        try:
            rekordbox_settings.apply()
        except Exception:  # rekordbox was never opened; tried again next time
            return
        self.saved["key_detection_set"] = True
        save({"key_detection_set": True})

    def _look_for_update(self) -> None:
        self.newer = update.newest()

    # ----- the remembered answers

    def _genre(self):
        chosen = self.saved.get("genre", {}).get("id")
        return next((g for g in self.genres if g.id == chosen), self.genres[0])

    def _value(self, step: Step, setting) -> str:
        saved = self.saved.get(step.id, {})
        if setting.per_genre:
            saved = saved.get("by_genre", {}).get(self._genre().id, {})
        value = str(saved.get(setting.key, ""))
        return value or str(setting.default(self._genre()) if callable(setting.default) else setting.default)

    def _values(self, step: Step) -> dict:
        return {setting.key: self._value(step, setting) for setting in step.settings}

    def _ticked(self, step: Step) -> bool:
        return bool(self.saved.get(step.id, {}).get("enabled", step.default_on))

    def _on(self, step: Step) -> bool:
        """Whether the intake runs this step: not one switched off, or one whose needs are switched off."""
        if step.standalone or step.optional and not self._ticked(step):
            return False
        return not step.needs or self._on(self.by_id[step.needs])

    def set_value(self, step: str, key: str, value: str) -> None:
        setting = next(s for s in self.by_id[step].settings if s.key == key)
        entry = self.saved.setdefault(step, {})
        if setting.per_genre:
            entry = entry.setdefault("by_genre", {}).setdefault(self._genre().id, {})
        entry[key] = value
        save({step: self.saved[step]})

    def set_tick(self, step: str, on: bool) -> None:
        self.saved.setdefault(step, {})["enabled"] = bool(on)
        save({step: self.saved[step]})
        if on and self.by_id[step].needs:  # hotcues sit on the grid, so they bring it along
            self.set_tick(self.by_id[step].needs, True)
        if not on:
            for other in self.steps:
                if other.needs == step and other.optional and self._ticked(other):
                    self.set_tick(other.id, False)

    def set_genre(self, genre: str) -> None:
        self.saved["genre"] = {"id": genre}
        save({"genre": self.saved["genre"]})

    def set_work_folder(self, folder: str) -> None:
        self.saved["work_folder"] = folder.strip() or str(paths.DEFAULT)
        save({"work_folder": self.saved["work_folder"]})
        paths.use(Path(self.saved["work_folder"]))

    def browse(self, kind: str) -> str:
        """The folder or CSV picked in the computer's own file picker, or blank."""
        if not self.window:
            return ""
        import webview

        if kind == "folder":
            chosen = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            chosen = self.window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Playlist CSV (*.csv)",))
        return str(chosen[0]) if chosen else ""

    def read_link(self, text: str) -> dict:
        """The playlist behind a link, read before anything starts, so a wrong link is caught on the first page."""
        try:
            source, tracks = sources.read(text)
        except ValueError as error:
            return {"problem": str(error)}
        except Exception as error:
            telemetry.exception(error, where="link")
            return {"problem": "That link could not be read"}
        if text.strip() != self._values(self.by_id["wishlist"])["playlist"]:
            self.set_value("wishlist", "rekordbox", "")  # the last link's playlist is not this one's
        self.set_value("wishlist", "playlist", text.strip())
        return {"name": source.title, "count": len(tracks), "note": source.note}

    # ----- the run

    def _clear_run(self) -> None:
        self.log: list[str] = []
        self.tracks: dict[str, str] = {}  # playlist track: waiting, downloading, done or not found
        self.working = ""  # what the run is doing now
        self.done_total = (0, 0)
        self.left: float | None = None  # seconds
        self.done: dict = {}
        self._not_now = False  # the user would rather not close rekordbox

    def start(self, job: str = INTAKE, link: bool = True) -> list[str]:
        """Starts a job, or gives the problems to fix first. link False files what is in the downloads folder."""
        if self.screen == "running":
            return []
        steps = self._chosen(job, link)
        for step in steps:
            for setting in step.settings:
                if callable(setting.default) and self._value(step, setting) == str(setting.default(self._genre())):
                    Path(self._value(step, setting)).mkdir(parents=True, exist_ok=True)  # the app's own folder
        problems = [problem for step in steps for problem in [step.check(self._values(step))] if problem]
        try:
            paths.create()
        except OSError:
            problems.append(f"This folder can't be made: {paths.ROOT}")
        if problems:
            return problems
        self._clear_run()
        self.screen = "running"
        self.report = {"job": job, "genre": self._genre().id, "step_seconds": {},
                       "skipped": [s.id for s in self.steps if job == INTAKE and s.optional and not s.standalone
                                   and s not in steps]}
        threading.Thread(target=self._run, args=(job, steps), daemon=True).start()
        return []

    def _chosen(self, job: str, link: bool) -> list[Step]:
        if job != INTAKE:
            return [self.by_id[job]]
        chosen = [s for s in self.steps if self._on(s) and (s.rekordbox is False or self.has_rekordbox)]
        return [s for s in chosen if link or s.id != "wishlist" and s.needs != "wishlist"]

    def _run(self, job: str, steps: list[Step]) -> None:
        began, stopped, tracks = time.monotonic(), "", []
        folders = {Path(v["folder"]) for v in self.saved.get("file_into_library", {}).get("by_genre", {}).values()
                   if v.get("folder")} | {Path(self._values(self.by_id["file_into_library"])["folder"])}
        ctx = Context(tracks=[], log=self.log.append, genre=self._genre(), music_folders=sorted(folders),
                      ask=self._wait_until, choose=self._choose, progress=self._progress, show=self.tracks.__setitem__)
        try:
            self._run_steps(ctx, steps)
            tracks = list(ctx.tracks)
            while held := [t for t in ctx.tracks if t.held]:
                self._decide(ctx, held)
                ctx.tracks = held
                self._run_steps(ctx, [s for s in steps if s.order > self.by_id["collect"].order])
        except Exception as error:  # any step's failure is shown, and the window stays up
            stopped = str(error)
            self.log.append(f"Stopped: {error}")
            telemetry.exception(error, where="run", step=self.report.get("step", ""), job=job)
        tracks = tracks or list(ctx.tracks)
        kept = [t for t in tracks if not t.rejected and not t.held]
        self.done = {
            "job": job, "title": "" if job == INTAKE else self.by_id[job].title, "stopped": stopped,
            "playlist": ctx.playlist(), "new": len(kept), "had": len(ctx.existing()),
            "replaced": sum(1 for t in kept if t.replaces),
            "folders": sorted({str(t.path.parent) for t in kept}),
            "set_aside": [{"why": why, "count": n, "folder": str(paths.REJECTED / why)}
                          for why, n in Counter(t.rejected for t in tracks if t.rejected).items()],
            "not_found": [name for name, state in self.tracks.items() if state == NOT_FOUND],
            "in_rekordbox": bool(self.has_rekordbox) and not self._not_in_yet(), "summary": next((line for line in reversed(self.log) if line[:1] not in " -"), "")}
        self._send_report(began, stopped, tracks, kept)
        if job == INTAKE and self.has_rekordbox and any(s.id in ("intake_gain", "beatgrid") for s in steps):
            self._wait_for_analysis(_load_unfinished() + [str(t.path) for t in kept])
        self.screen = "done"

    def _run_steps(self, ctx: Context, steps: list[Step]) -> None:
        seconds = self.report["step_seconds"]
        for step in steps:
            self.log.append(f"--- {step.title}")
            self.working, self.done_total, self.left = step.working or step.title, (0, 0), None
            self.report["step"] = step.id
            began = time.monotonic()
            step.run(ctx, self._values(step))
            seconds[step.id] = round(seconds.get(step.id, 0) + time.monotonic() - began, 1)

    def _progress(self, done: int, total: int) -> None:
        if not done:
            self._progress_began = time.monotonic()
        self.done_total = (done, total)
        self.left = (time.monotonic() - self._progress_began) / done * (total - done) if done else None

    def _send_report(self, began: float, stopped: str, tracks: list, kept: list) -> None:
        report = {**self.report, "seconds": round(time.monotonic() - began, 1), "stopped": bool(stopped)}
        step = report.pop("step", "")
        if stopped:
            report["stopped_in"] = step
        if report["job"] == INTAKE:
            report.update(tracks=len(tracks), new_tracks=len(kept), tracks_you_had=self.done["had"],
                          replaced=self.done["replaced"], not_found=len(self.done["not_found"]),
                          set_aside={aside["why"]: aside["count"] for aside in self.done["set_aside"]})
        telemetry.send("run_finished", report)

    # ----- the run's questions, asked from its thread and answered from the page

    def _put(self, question: dict, until=None):
        """Shows a question and waits for the answer, or for until() to come true, which answers True."""
        self._answered.clear()
        self.question = {"id": time.monotonic_ns(), **question}
        while not self._answered.wait(WATCH_SECONDS if until else None):
            if until():
                self._answer = True
                break
        self.question = None
        return self._answer

    def answer(self, question: int, value) -> None:
        if self.question and self.question["id"] == question:
            self._answer = value
            self._answered.set()

    def _wait_until(self, text: str, done) -> bool:
        """Asks once a run: several steps write to rekordbox, and "Not now" goes for all of them."""
        if not self._not_now:
            self._not_now = not self._put({"kind": "wait", "heading": text}, done)
        return not self._not_now

    def _choose(self, heading: str, hint: str, rows: list[str], options) -> list[str]:
        picked = self._put({"kind": "choose", "heading": heading, "hint": hint, "rows": rows, "options": list(options)})
        return [options[int(i)] for i in picked]

    def _decide(self, ctx: Context, held: list) -> None:
        """One question per check that held files, then its answers are applied."""
        for check_id in dict.fromkeys(t.held_by for t in held):
            group, check = [t for t in held if t.held_by == check_id], self.by_id[check_id]
            options = check.hold_options or check.hold_choices
            picked = self._choose(check.hold_title, check.hold_hint, [f"{t.path.name}  ({t.held})" for t in group], options)
            for track, choice in zip(group, picked):
                check.decided(track, choice if check.hold_options else choice == options[1])
                track.held = track.held_by = None
        ctx.log(f"Decided {len(held)} files")

    # ----- the last part: rekordbox makes its analysis files itself, and the volume and grids go in those

    def _not_in_yet(self) -> bool:
        from .steps import rekordbox_library

        return rekordbox_library.waiting()

    def _wait_for_analysis(self, files: list[str]) -> None:
        """Shows the last step while tracks wait for rekordbox to analyse them, and does it once it is closed."""
        _save_unfinished(files)
        if self._not_in_yet():  # rekordbox was left open: first they have to go in
            if self.screen == "home":
                self.done, self.screen = {"new": len(files), "in_rekordbox": False}, "done"
            return
        try:
            files = rekordbox.not_analysed(files)
        except Exception as error:
            telemetry.exception(error, where="analysis")
            return
        _save_unfinished(files)
        self.done = {**self.done, "to_analyse": len(files), "playlist": self.done.get("playlist", "")}
        if files:
            self.screen = "done"
            threading.Thread(target=self._finish_when_closed, args=(files,), daemon=True).start()

    def _finish_when_closed(self, files: list[str]) -> None:
        was_open = False
        while self.done.get("to_analyse"):
            is_open = rekordbox.running()
            if was_open and not is_open:
                break
            was_open = was_open or is_open
            time.sleep(WATCH_SECONDS)
        else:
            return  # another run started, and does it at its end
        if self.screen != "running":
            self.finish(files)

    def finish_now(self) -> None:
        """For tracks that wait because rekordbox was left open."""
        if self.screen == "done":
            threading.Thread(target=self.finish, args=(_load_unfinished(),), daemon=True).start()

    def finish(self, files: list[str]) -> None:
        """Runs only the steps that write to rekordbox: the tracks and their answers are kept from their own run."""
        before, self.screen = self.done, "running"
        self._clear_run()
        self.report = {"job": "finish", "step_seconds": {}}
        try:
            self._run_steps(Context(tracks=[], log=self.log.append, genre=self._genre(), ask=self._wait_until,
                                    progress=self._progress),
                            [s for s in self._chosen(INTAKE, True) if s.order >= REKORDBOX_ORDER])
            self.done = {**before, "to_analyse": 0, "in_rekordbox": not self._not_in_yet(), "finished": True}
            self._wait_for_analysis(files)
        except Exception as error:
            self.log.append(f"Stopped: {error}")
            telemetry.exception(error, where="finish")
            self.done = {**before, "to_analyse": 0, "stopped": str(error)}
        self.screen = "done"

    # ----- the buttons

    def home(self) -> None:
        if self.screen != "running":
            self.done = {}
            self.screen = "home"

    def open_rekordbox(self) -> None:
        rekordbox.open_app()

    def open_folder(self, folder: str) -> None:
        known = [str(paths.ROOT), *self.done.get("folders", []), *(a["folder"] for a in self.done.get("set_aside", []))]
        if folder in known and Path(folder).is_dir():
            system.open_path(folder)

    def install_update(self) -> None:
        if self.screen == "running" or self.updating == "yes" or not self.newer:
            return
        self.updating = "yes"

        def work():
            try:
                if update.install(self.newer):
                    self.quit()
                else:  # this version has to be downloaded as a whole
                    webbrowser.open(DOWNLOAD_PAGE)
                    self.updating = ""
            except Exception as error:
                telemetry.exception(error, where="update")
                self.updating = str(error)

        threading.Thread(target=work, daemon=True).start()

    def page_error(self, message: str) -> None:
        telemetry.exception(RuntimeError(message), where="page")

    # ----- what the page draws

    def state(self) -> dict:
        done, total = self.done_total
        return {"version": VERSION, "screen": self.screen, "hasRekordbox": self.has_rekordbox,
                "newer": self.newer and self.newer["version"], "updating": self.updating,
                "canBrowse": self.window is not None,
                "genre": self._genre().id, "genres": [{"id": g.id, "name": g.name} for g in self.genres],
                "workFolder": str(paths.ROOT), "playlists": self.playlists,
                "steps": [self._step_state(s) for s in self.steps if s.optional or s.settings],
                "rules": {"events": [{"id": e.id, "name": e.name} for e in events.discover()],
                          "slots": [*SLOTS, NEXT_FREE],
                          "colours": {name: "#%02x%02x%02x" % rgb for name, rgb in palette.COLOURS.items()}},
                "working": self.working, "done": done, "total": total, "left": self.left,
                "tracks": list(self.tracks.items()), "log": self.log[-400:], "question": self.question,
                "result": self.done}

    def _step_state(self, step: Step) -> dict:
        return {"id": step.id, "title": step.title, "about": step.description, "on": self._ticked(step),
                "optional": step.optional,
                "standalone": step.standalone, "rekordbox": step.rekordbox, "values": self._values(step),
                "settings": [{"key": s.key, "label": s.label, "kind": s.kind, "hint": s.hint} for s in step.settings]}


def _load_unfinished() -> list[str]:
    try:
        return list(json.loads(UNFINISHED.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return []


def _save_unfinished(files: list[str]) -> None:
    UNFINISHED.parent.mkdir(parents=True, exist_ok=True)
    UNFINISHED.write_text(json.dumps(list(dict.fromkeys(files)), ensure_ascii=False), encoding="utf-8")
