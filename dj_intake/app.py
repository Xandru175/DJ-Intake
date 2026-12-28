"""The guide: one page at a time, from what to do to what landed in rekordbox.

Pages come from the steps in dj_intake/steps. Each optional step gets a page that asks whether to
do it, with its settings, so a new step file adds a page. A setting can ask for a page of its own
(Setting.page). The app adds the first page, the genre and folders page, Ready to go, the run, a
page per question the run asks, and Done. Every answer is remembered for next time.
"""

import json
import queue
import subprocess
import threading
import time
import tkinter as tk
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from . import genres, paths, rekordbox, system, telemetry, update
from .steps import GENRE_PAGE, Context, discover

SETTINGS_FILE = paths.SETTINGS
INTAKE = "intake"  # the job that brings a playlist in; the other jobs are standalone step ids
GENRE_ORDER = 6  # the genre and folders page: after where the tracks come from, before downloading
GRAY, RED, LINK = "gray", "#b00020", "#1a5fb4"
WRAP = 560


def load_saved() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    """Merge data into the saved settings, so saving one part never drops another."""
    merged = {**load_saved(), **data}
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")


@dataclass(eq=False)
class Page:
    title: str  # in the stage list down the left
    build: Callable  # fills the page, given its frame
    heading: str = ""  # blank uses the title
    hint: str = ""
    group: str = "setup"  # setup, run, question, held or done: Back and the stage list stay inside one group
    steps: tuple = ()  # steps whose settings are on this page, so a problem can send you here
    shown: Callable[[], bool] = lambda: True
    leave: Callable[[], list[str]] = lambda: []  # problems that stop Next
    next_text: str = "Next"  # blank: no Next, as while the run works
    on_next: Callable | None = None  # instead of going to the next page


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.steps = discover()
        self.by_id = {s.id: s for s in self.steps}
        self.saved = load_saved()
        self.genres = genres.discover()
        self.messages: queue.Queue = queue.Queue()
        self.playlist_names: list[str] = []
        self.pickers: list[ttk.Combobox] = []
        self.ctx: Context | None = None
        self.all_tracks: list = []
        self.stopped = ""
        self.newer: dict | None = None  # a newer release on GitHub, offered in the stage list
        self.run_report: dict = {}
        telemetry.catch_crashes(root)
        telemetry.opened()
        self._in_background("dj_intake.drop_data")
        self._in_background("dj_intake.made")
        self._make_values()

        root.title("DJ Intake")
        root.geometry(self.saved.get("window", "860x720"))
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._layout()
        self.pages_job = self.job.get()
        self.pages = self._setup_pages()
        self.reached: set[tuple[str, str]] = set()
        self._show(self.pages[0])
        threading.Thread(target=self._load_playlists, daemon=True).start()
        threading.Thread(target=lambda: self.messages.put(("newer", update.newest())), daemon=True).start()
        root.after(100, self._drain)

    def _in_background(self, module: str):
        """Runs a module in its own low-priority process, so the window never waits on it."""
        try:
            subprocess.Popen([str(system.windowless_python()), "-m", module],
                             cwd=telemetry.APP_FOLDER, **system.quiet(),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def _update(self):
        newer = self.newer
        if not messagebox.askyesno("DJ Intake", f"Update to version {newer['version']}?\n\n{newer['notes']}\n\n"
                                   "The app closes, a window installs anything new, and the app opens again. "
                                   "Your settings are kept.", parent=self.root):
            return

        def work():
            try:
                update.install(newer["url"])
                self.messages.put(("updated", ""))
            except Exception as error:
                telemetry.exception(error, where="update")
                self.messages.put(("updated", str(error)))

        threading.Thread(target=work, daemon=True).start()

    # ----- remembered values: one per setting, kept while you move between pages

    def _make_values(self):
        saved_genre = self.saved.get("genre", {}).get("id")
        genre = next((g for g in self.genres if g.id == saved_genre), self.genres[0])
        self.genre_name = tk.StringVar(value=genre.name)
        self.shown_genre = genre.id
        self.work_folder = tk.StringVar(value=str(paths.ROOT))
        jobs = [INTAKE] + [s.id for s in self.steps if s.standalone and s.built]
        self.job = tk.StringVar(value=self.saved.get("mode") if self.saved.get("mode") in jobs else INTAKE)
        # settings remembered per genre: {step id: {genre id: {key: value}}}
        self.by_genre: dict[str, dict] = {s.id: self.saved.get(s.id, {}).get("by_genre", {}) for s in self.steps}
        self.per_genre: list[tuple[str, object, tk.StringVar]] = []
        self.ticks: dict[str, tk.BooleanVar] = {}
        self.fields: dict[str, dict[str, tk.StringVar]] = {}
        for step in self.steps:
            saved = self.saved.get(step.id, {})
            on = bool(saved.get("enabled", step.default_on)) and step.built and not step.standalone
            self.ticks[step.id] = tk.BooleanVar(value=on)
            self.fields[step.id] = {}
            for setting in step.settings:
                if setting.per_genre:
                    value = self.by_genre[step.id].get(self.shown_genre, {}).get(setting.key, setting.default)
                else:
                    value = saved.get(setting.key, setting.default)
                var = tk.StringVar(value=str(value))
                self.fields[step.id][setting.key] = var
                if setting.per_genre:
                    self.per_genre.append((step.id, setting, var))

    def _remember_genre_values(self):
        for step_id, setting, value in self.per_genre:
            self.by_genre[step_id].setdefault(self.shown_genre, {})[setting.key] = value.get()

    def _switch_genre(self):
        self._remember_genre_values()
        self.shown_genre = self._genre().id
        for step_id, setting, value in self.per_genre:
            value.set(str(self.by_genre[step_id].get(self.shown_genre, {}).get(setting.key, setting.default)))

    def _genre(self):
        return next(g for g in self.genres if g.name == self.genre_name.get())

    def _collect_settings(self) -> dict:
        self._remember_genre_values()
        data = {}
        for step in self.steps:
            values = {k: v.get() for k, v in self.fields[step.id].items()}
            data[step.id] = {"enabled": self.ticks[step.id].get(), **values} if step.optional else {}
            if self.by_genre[step.id]:
                data[step.id]["by_genre"] = self.by_genre[step.id]
        data["genre"] = {"id": self._genre().id}
        data["work_folder"] = self.work_folder.get().strip() or str(paths.DEFAULT)
        data["mode"] = self.job.get()
        return data

    def _close(self):
        data = self._collect_settings()
        if self.root.state() == "normal":  # a maximised or minimised size is not a preference
            data["window"] = self.root.geometry()
        save(data)
        self.root.destroy()

    # ----- the window: stage list on the left, the page on the right, Back and Next under it

    def _layout(self):
        root = self.root
        self.stage_list = ttk.Frame(root, padding=(14, 14, 10, 14), width=200)
        self.stage_list.pack(side="left", fill="y")
        ttk.Separator(root, orient="vertical").pack(side="left", fill="y")
        right = ttk.Frame(root)
        right.pack(side="left", fill="both", expand=True)

        nav = ttk.Frame(right, padding=(14, 6, 14, 14))
        nav.pack(side="bottom", fill="x")
        self.back_button = ttk.Button(nav, text="Back", command=self._back)
        self.back_button.pack(side="left")
        self.next_button = ttk.Button(nav, text="Next", command=self._next)
        self.next_button.pack(side="right")

        head = ttk.Frame(right, padding=(14, 14, 14, 4))
        head.pack(side="top", fill="x")
        self.heading = ttk.Label(head, font=(system.FONT, 14, "bold"), wraplength=WRAP, justify="left")
        self.heading.pack(anchor="w")
        self.hint = ttk.Label(head, foreground=GRAY, wraplength=WRAP, justify="left")
        self.hint.pack(anchor="w", pady=(2, 0))
        self.problems = ttk.Label(head, foreground=RED, wraplength=WRAP, justify="left")
        self.problems.pack(anchor="w")

        self.log_frame = ttk.Frame(right, padding=(14, 4, 14, 0))  # shown on the run's pages
        self.log_box = tk.Text(self.log_frame, height=12, width=80, state="disabled")
        self.log_box.pack(fill="both", expand=True)
        self.body = self._scroll_area(right)

    def _scroll_area(self, parent) -> ttk.Frame:
        self.scroll_holder = holder = ttk.Frame(parent)
        holder.pack(side="top", fill="both", expand=True)
        self.canvas = canvas = tk.Canvas(holder, highlightthickness=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(canvas, padding=(14, 4, 14, 14))
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))

        def wheel(event):
            if self.root.winfo_containing(event.x_root, event.y_root) is not self.log_box:
                if inner.winfo_reqheight() > canvas.winfo_height():
                    canvas.yview_scroll(system.wheel_steps(event.delta), "units")

        self.root.bind_all("<MouseWheel>", wheel)
        return inner

    # ----- moving between pages

    def _key(self, page: Page) -> tuple[str, str]:
        return page.group, page.title

    def _visible(self, group: str) -> list[Page]:
        return [p for p in self.pages if p.group == group and p.shown()]

    def _show(self, page: Page):
        self.at = page
        self.reached.add(self._key(page))
        for child in self.body.winfo_children():
            child.destroy()
        self.pickers = []
        self.heading.configure(text=page.heading or page.title)
        self.hint.configure(text=page.hint)
        self.problems.configure(text="")
        page.build(self.body)
        self.canvas.yview_moveto(0)
        if page.group == "setup":
            self.log_frame.pack_forget()
        elif not self.log_frame.winfo_manager():
            self.log_frame.pack(side="bottom", fill="both", before=self.scroll_holder)
        visible = self._visible(page.group)
        self.back_button.state(["!disabled"] if visible.index(page) > 0 else ["disabled"])
        if page.next_text:
            self.next_button.configure(text=page.next_text)
            self.next_button.pack(side="right")
        else:
            self.next_button.pack_forget()
        self._draw_stages()

    def _next(self):
        page = self.at
        problems = page.leave()
        if problems:
            self.problems.configure(text="\n".join(problems))
            return
        if page.on_next:
            page.on_next()
            return
        visible = self._visible(page.group)
        at = visible.index(page)
        if at + 1 < len(visible):
            self._show(visible[at + 1])

    def _back(self):
        visible = self._visible(self.at.group)
        at = visible.index(self.at)
        if at > 0:
            self._show(visible[at - 1])

    def _can_go(self, page: Page) -> bool:
        return page is not self.at and page.group == self.at.group and self._key(page) in self.reached

    def _draw_stages(self):
        for child in self.stage_list.winfo_children():
            child.destroy()
        ttk.Label(self.stage_list, text="DJ Intake", font=(system.FONT, 11, "bold")).pack(anchor="w", pady=(0, 8))
        for page in self.pages:
            if not page.shown():
                continue
            if page is self.at:
                label = ttk.Label(self.stage_list, text=f"> {page.title}", font=(system.FONT, 9, "bold"))
            elif self._can_go(page):
                label = ttk.Label(self.stage_list, text=f"  {page.title}", foreground=LINK, cursor="hand2")
                label.bind("<Button-1>", lambda _, p=page: self._show(p))
            else:
                label = ttk.Label(self.stage_list, text=f"  {page.title}", foreground=GRAY)
            label.pack(anchor="w", pady=1)
        if self.newer and self.at.group == "setup":  # never mid-run
            ttk.Separator(self.stage_list).pack(fill="x", pady=(16, 8))
            ttk.Label(self.stage_list, text=f"Version {self.newer['version']} is out").pack(anchor="w")
            ttk.Button(self.stage_list, text="Update", command=self._update).pack(anchor="w", pady=(4, 0))

    # ----- the pages before the run

    def _intake(self) -> bool:
        return self.job.get() == INTAKE

    def _flow(self) -> list:
        """The steps this job asks about, in order."""
        if self._intake():
            return [s for s in self.steps if s.optional and not s.standalone]
        main = self.by_id[self.job.get()]
        return sorted([main] + [self.by_id[i] for i in main.uses if i in self.by_id], key=lambda s: s.order)

    def _on(self, step) -> bool:
        """Whether the step runs in this job: an intake step you skip, or whose needs you skip, does not."""
        if not self._intake():
            return True
        if step.needs and not (self.by_id[step.needs].built and self.ticks[step.needs].get()):
            return False
        return not step.optional or self.ticks[step.id].get()

    def _needs_met(self, step) -> bool:
        return not (self._intake() and step.needs and not self.ticks[step.needs].get())

    def _setup_pages(self) -> list[Page]:
        intake = self._intake()
        flow = self._flow()
        genre_steps = tuple(s for s in flow if any(st.page == GENRE_PAGE for st in s.settings))
        genre_page = Page(
            "Genre and folders", self._genre_page, steps=genre_steps,
            heading="What genre is this batch, and where do the files go?" if intake else "What genre are these tracks?",
            hint="The genre sets the BPM range and where the drop is looked for. Each genre has its own music folder.",
            leave=lambda: self._problems_on(GENRE_PAGE))
        entries = [((GENRE_ORDER, 0, 0, 0), genre_page)]
        for index, step in enumerate(flow):
            entries.append(((step.order, 1, index, 0), Page(
                step.title, lambda f, s=step: self._step_page(f, s),
                heading=(step.question or step.title) if intake or step.standalone else step.title,
                hint=step.description, steps=(step,), shown=lambda s=step: self._needs_met(s),
                leave=lambda s=step: self._problems_on("", s))))
            own_pages = dict.fromkeys(st.page for st in step.settings if st.page and st.page != GENRE_PAGE)
            for n, question in enumerate(own_pages, 1):
                label = next(st.label for st in step.settings if st.page == question)
                entries.append(((step.order, 1, index, n), Page(
                    label, lambda f, s=step, q=question: self._settings(f, s, q), heading=question, steps=(step,),
                    shown=lambda s=step: self._needs_met(s) and self._on(s),
                    leave=lambda s=step, q=question: self._problems_on(q, s))))
        start = Page("What to do", self._start_page, heading="What do you want to do?", on_next=self._after_start)
        ready = Page("Ready to go", self._ready_page, hint="Check it reads right, then press Start.",
                     next_text="Start", on_next=self._start)
        return [start] + [page for _, page in sorted(entries, key=lambda e: e[0])] + [ready]

    def _start_page(self, frame):
        jobs = [(INTAKE, "Bring a playlist into rekordbox",
                 "Gets the tracks you do not have, checks them, files them in your music folder and adds "
                 "them to a rekordbox playlist.")]
        jobs += [(s.id, s.title, s.description) for s in self.steps if s.standalone and s.built]
        for value, text, hint in jobs:
            ttk.Radiobutton(frame, text=text, value=value, variable=self.job).pack(anchor="w", pady=(8, 0))
            ttk.Label(frame, text=hint, foreground=GRAY, wraplength=WRAP - 30, justify="left").pack(anchor="w", padx=22)
        if "genre" in self.saved:  # there is a last time
            ttk.Separator(frame).pack(fill="x", pady=16)
            ttk.Button(frame, text="Same as last time", command=lambda: self._after_start(jump=True)).pack(anchor="w")
            ttk.Label(frame, text="Goes straight to Ready to go with every answer from last time. "
                      "You can still go back to any page from there.",
                      foreground=GRAY, wraplength=WRAP - 30, justify="left").pack(anchor="w", pady=(2, 0))

    def _after_start(self, jump=False):
        if self.job.get() != self.pages_job:
            self.pages_job = self.job.get()
            self.pages = self._setup_pages()
            self.reached = {self._key(self.pages[0])}
        visible = self._visible("setup")
        if jump:
            self.reached.update(self._key(p) for p in visible)
            self._show(visible[-1])
        else:
            self._show(visible[1])

    def _genre_page(self, frame):
        line = ttk.Frame(frame)
        line.pack(anchor="w", pady=(0, 6))
        ttk.Label(line, text="Genre", width=22).pack(side="left")
        picker = ttk.Combobox(line, textvariable=self.genre_name, values=[g.name for g in self.genres],
                              state="readonly", width=20)
        picker.pack(side="left")
        picker.bind("<<ComboboxSelected>>", lambda _: self._switch_genre())
        for step in self._flow():
            if self._on(step):
                self._settings(frame, step, GENRE_PAGE)
        if self._intake():
            line = ttk.Frame(frame)
            line.pack(anchor="w", pady=(6, 0))
            ttk.Label(line, text="Downloads folder", width=22).pack(side="left")
            ttk.Entry(line, textvariable=self.work_folder, width=40).pack(side="left")
            ttk.Button(line, text="Browse", command=lambda: self._browse(self.work_folder, "folder")).pack(
                side="left", padx=4)
            ttk.Label(frame, text="Where downloads land before they are checked and filed, with the wishlist and "
                      "the rekordbox XML.", foreground=GRAY, wraplength=WRAP, justify="left").pack(anchor="w")

    def _step_page(self, frame, step):
        if not (self._intake() and step.optional):  # a job's own step, or one it uses: settings only
            self._settings(frame, step, "")
            return
        if not step.built:
            ttk.Label(frame, text="Not built yet, so this is skipped.", foreground=GRAY).pack(anchor="w")
            return
        tick = self.ticks[step.id]
        fields = ttk.Frame(frame)

        def picked():
            if tick.get():
                fields.pack(anchor="w", fill="x", pady=(10, 0))
            else:
                fields.pack_forget()
            self._draw_stages()  # skipping a step can hide the pages that come with it

        for text, value in ((step.do_label, True), (step.skip_label, False)):
            ttk.Radiobutton(frame, text=text, value=value, variable=tick, command=picked).pack(anchor="w", pady=2)
        self._settings(fields, step, "")
        picked()

    def _settings(self, frame, step, page: str):
        for setting in step.settings:
            if setting.page == page:
                self._field(frame, step, setting)

    def _field(self, parent, step, setting):
        value = self.fields[step.id][setting.key]
        line = ttk.Frame(parent)
        line.pack(anchor="w", fill="x", pady=2)
        if setting.kind == "rules":
            RulesEditor(line, value)
            return
        if setting.kind == "tick":
            ttk.Checkbutton(line, text=setting.label, variable=value, onvalue="1", offvalue="0").pack(side="left")
            return
        ttk.Label(line, text=setting.label, width=22).pack(side="left")
        if setting.kind == "playlist":
            picker = ttk.Combobox(line, textvariable=value, width=40, values=self.playlist_names)
            picker.pack(side="left")
            self.pickers.append(picker)
            ttk.Label(parent, text="Pick one of your rekordbox playlists or type a new name. Left blank, it is "
                      "named after the day.", foreground=GRAY, wraplength=WRAP, justify="left").pack(anchor="w")
            return
        entry = ttk.Entry(line, textvariable=value, width=40 if setting.unit == "" else 8,
                          show="*" if setting.kind == "secret" else "")
        entry.pack(side="left")
        if setting.kind in ("file", "folder"):
            ttk.Button(line, text="Browse", command=lambda: self._browse(value, setting.kind)).pack(side="left", padx=4)
        if setting.unit:
            ttk.Label(line, text=setting.unit).pack(side="left", padx=4)

    def _browse(self, value: tk.StringVar, kind: str):
        if kind == "folder":
            chosen = filedialog.askdirectory(initialdir=value.get() or None, mustexist=True)
        else:
            chosen = filedialog.askopenfilename(filetypes=[("Playlist CSV", "*.csv"), ("All files", "*.*")])
        if chosen:
            value.set(chosen)

    def _load_playlists(self):
        try:
            names = rekordbox.playlists()
        except Exception:  # no rekordbox: typing a name still works
            return
        self.messages.put(("playlists", names))

    # ----- problems: shown on the page that asks for the value, and all of them on Ready to go

    def _values(self, step) -> dict:
        self._remember_genre_values()
        return {k: v.get() for k, v in self.fields[step.id].items()}

    def _problems_on(self, page: str, only=None) -> list[str]:
        """Problems of the steps whose settings are all asked on this page; a step split over pages waits for Ready."""
        problems = []
        for step in [only] if only else self._flow():
            if not (step.built and self._on(step)) or any(s.page != page for s in step.settings):
                continue
            if page == GENRE_PAGE and not step.settings:
                continue
            problem = step.check(self._values(step))
            if problem:
                problems.append(problem)
        return problems

    def _all_problems(self) -> list[tuple[object, str]]:
        """(step, problem) for every step this job runs, as the run would check them."""
        if self._intake():
            chosen = [s for s in self.steps if not s.standalone and s.built and self._on(s)]
        else:
            chosen = self._flow()
        return [(step, problem) for step in chosen for problem in [step.check(self._values(step))] if problem]

    def _page_of(self, step) -> Page | None:
        return next((p for p in self._visible("setup") if step in p.steps), None)

    def _ready_page(self, frame):
        problems = self._all_problems()
        if problems:
            ttk.Label(frame, text="Fix these first", foreground=RED, font=(system.FONT, 10, "bold")).pack(anchor="w")
            for step, problem in problems:
                line = ttk.Frame(frame)
                line.pack(anchor="w", fill="x", pady=1)
                page = self._page_of(step)
                if page:
                    ttk.Button(line, text="Fix", width=5, command=lambda p=page: self._show(p)).pack(side="left")
                ttk.Label(line, text=f"{step.title}: {problem}", foreground=RED, wraplength=WRAP - 60,
                          justify="left").pack(side="left", padx=6)
            ttk.Separator(frame).pack(fill="x", pady=10)
        rows = [("Job", "Bring a playlist into rekordbox" if self._intake() else self.by_id[self.job.get()].title),
                ("Genre", self.genre_name.get())]
        if self._intake():
            rows.append(("Downloads folder", self.work_folder.get()))
        for step in self._flow():
            if self._intake() and step.optional:
                rows.append((step.title, "Yes" if self._on(step) else "Skipped"))
            if self._on(step):
                values = self._values(step)
                rows += [(f"    {s.label}", self._shown_value(s, values[s.key])) for s in step.settings]
        table = ttk.Frame(frame)
        table.pack(anchor="w", fill="x")
        for line, (label, value) in enumerate(rows):
            ttk.Label(table, text=label, foreground=GRAY if label.startswith(" ") else "").grid(
                row=line, column=0, sticky="nw", padx=(0, 16), pady=1)
            ttk.Label(table, text=value, wraplength=WRAP - 220, justify="left").grid(row=line, column=1, sticky="w")

    def _shown_value(self, setting, value: str) -> str:
        if setting.kind == "secret":
            return "set" if value else "not set"
        if setting.kind == "tick":
            return "Yes" if value == "1" else "No"
        if setting.kind == "rules":
            try:
                return f"{len(json.loads(value or '[]'))} rules"
            except ValueError:
                return "none"
        if setting.kind == "playlist" and not value.strip():
            return "named after the day"
        return f"{value} {setting.unit}".strip() if value.strip() else "blank"

    # ----- the run

    def _start(self):
        if self._all_problems():
            self._show(self.at)  # redraws the list of what to fix
            return
        data = self._collect_settings()
        save(data)
        self.saved = load_saved()
        try:
            paths.use(Path(data["work_folder"]))
            paths.create()
        except OSError:
            self.problems.configure(text=f"Downloads folder can't be made: {data['work_folder']}")
            return
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.ctx, self.all_tracks, self.stopped = None, [], ""
        skipped = [s.id for s in self.steps if self._intake() and s.optional and not s.standalone and not self._on(s)]
        self.run_report = {"job": data["mode"], "genre": data["genre"]["id"], "skipped": skipped,
                           "step_seconds": {}, "started": time.monotonic()}
        self.running = Page("Working", self._running_page, group="run", next_text="",
                            hint="Each step shows in the log below as it runs. Questions come up here.")
        self.pages = [p for p in self.pages if p.group == "setup"] + [self.running]
        only = None if self._intake() else self.by_id[self.job.get()]
        threading.Thread(target=self._run_steps, args=(data, None, -1, only), daemon=True).start()
        self._show(self.running)

    def _running_page(self, frame):
        self.bar = ttk.Progressbar(frame, mode="indeterminate", length=320)
        self.bar.pack(anchor="w", pady=6)
        self.bar.start(12)
        self.bar_text = ttk.Label(frame, foreground=GRAY)
        self.bar_text.pack(anchor="w")

    def _show_progress(self, done: int, total: int, left: float | None):
        """Fills the bar to done of total, with the time left. A total of 0 sets it moving to and fro again."""
        if self.at is not self.running or not self.bar.winfo_exists():
            return
        if not total:
            self.bar.configure(mode="indeterminate")
            self.bar.start(12)
            self.bar_text.configure(text="")
            return
        self.bar.stop()
        self.bar.configure(mode="determinate", maximum=total, value=done)
        self.bar_text.configure(text=f"{done} of {total}" + (f", {_time_left(left)}" if left else ""))

    def _run_steps(self, data: dict, ctx: Context | None = None, after: int = -1, only=None):
        """Run every step you said yes to (and every always-on one) whose order is after `after`, or only `only`."""
        if ctx is None:
            genre = next(g for g in self.genres if g.id == data["genre"]["id"])
            folders = {Path(v["folder"]) for v in data["file_into_library"].get("by_genre", {}).values()
                       if v.get("folder")}
            ctx = Context(tracks=[], log=self.messages.put, genre=genre, music_folders=sorted(folders),
                          ask=self._ask, choose=self._choose, progress=self._progress)
        stopped, step = "", None
        timings = self.run_report["step_seconds"]
        try:
            for step in [only] if only else self.steps:
                if step.order <= after or not step.built:
                    continue
                if not only and (step.standalone or step.optional and not data[step.id]["enabled"]
                                 or step.needs and not data[step.needs].get("enabled")):
                    continue
                ctx.log(f"--- {step.title}")
                ctx.progress(0, 0)
                began = time.monotonic()
                step.run(ctx, data[step.id])
                timings[step.id] = round(timings.get(step.id, 0) + time.monotonic() - began, 1)
            if after < 0:
                self.all_tracks = list(ctx.tracks)
            held = [t for t in ctx.tracks if t.held]
            if held:
                ctx.log(f"{len(held)} files held for your decision")
                self.messages.put(("decide", data, ctx, held))
                return
            ctx.log("Done")
        except Exception as error:  # surface any step failure, keep the window alive
            stopped = str(error)
            ctx.log(f"Stopped: {error}")
            self.run_report["stopped_in"] = step.id if step else ""
            telemetry.exception(error, where="run", step=step.id if step else "", job=self.run_report["job"])
        self.messages.put(("finished", ctx, stopped))

    def _progress(self, done: int, total: int):
        """Called from the run's thread: how many tracks of the step are done, with the time left at its pace so far."""
        if not done:
            self.progress_began = time.monotonic()
        left = (time.monotonic() - self.progress_began) / done * (total - done) if done else None
        self.messages.put(("progress", done, total, left))

    def _ask(self, text: str) -> bool:
        """Called from the run's thread: shows the question on the window's thread and waits for the answer."""
        answered, answer = threading.Event(), {}
        self.messages.put(("ask", text, answered, answer))
        answered.wait()
        return answer["retry"]

    def _choose(self, heading: str, hint: str, rows: list[str], options) -> list[str]:
        """Called from the run's thread: a page of rows to decide, on the window's thread, and waits for the answers."""
        answered, answer = threading.Event(), {}
        self.messages.put(("choose", heading, hint, rows, options, answered, answer))
        answered.wait()
        return answer["picked"]

    def _show_choices(self, heading: str, hint: str, rows: list[str], options, answered, answer):
        picked = [tk.StringVar(value=options[0]) for _ in rows]

        def carry_on():
            answer["picked"] = [value.get() for value in picked]
            answered.set()
            self._show(self.running)

        page = Page(heading, lambda f: self._option_rows(f, rows, options, picked), heading=f"{heading} ({len(rows)})",
                    hint=hint, group="question", next_text="Carry on", on_next=carry_on)
        self.pages.append(page)
        self._show(page)

    def _decide(self, data: dict, ctx: Context, held: list):
        """A page per check that held files, one after another, then the run finishes."""
        checks = {s.id: s for s in self.steps}
        keep = {}
        pages = []
        for check_id in dict.fromkeys(t.held_by for t in held):
            group = [t for t in held if t.held_by == check_id]
            check = checks[check_id]
            names = [f"{track.path.name}  ({track.held})" for track in group]
            if check.hold_options:  # a choice per file, the first one picked
                picked = [tk.StringVar(value=check.hold_options[0]) for _ in group]
                build = lambda f, n=names, o=check.hold_options, v=picked: self._option_rows(f, n, o, v)
            else:
                picked = [tk.BooleanVar(value=False) for _ in group]
                build = lambda f, n=names, v=picked: self._tick_rows(f, n, v)
            keep.update(zip((t.path for t in group), picked))
            pages.append(Page(check.hold_title, build, heading=f"{check.hold_title} ({len(group)})",
                              hint=check.hold_hint, group="held"))

        def finish():
            for track in held:
                checks[track.held_by].decided(track, keep[track.path].get())
                track.held = track.held_by = None
            ctx.tracks = held
            ctx.log(f"Decided {len(held)} files")
            self._show(self.running)
            collect = self.by_id["collect"]
            threading.Thread(target=self._run_steps, args=(data, ctx, collect.order), daemon=True).start()

        pages[-1].next_text, pages[-1].on_next = "Finish", finish
        self.pages += pages
        self._show(pages[0])

    def _option_rows(self, frame, rows: list[str], options, picked: list[tk.StringVar]):
        """One line per row with its choices side by side, and a line that sets them all."""
        grid = ttk.Frame(frame)
        grid.pack(anchor="w", fill="x")
        if len(rows) > 1:
            ttk.Label(grid, text="All of them", foreground=GRAY).grid(row=0, column=0, sticky="w")
            for column, option in enumerate(options, 1):
                ttk.Button(grid, text=option, command=lambda o=option: [value.set(o) for value in picked]).grid(
                    row=0, column=column, padx=4, pady=(0, 4), sticky="w")
        for line, (text, value) in enumerate(zip(rows, picked), 1):
            ttk.Label(grid, text=text, wraplength=300, justify="left").grid(row=line, column=0, sticky="w", pady=1)
            for column, option in enumerate(options, 1):
                ttk.Radiobutton(grid, text=option, value=option, variable=value).grid(
                    row=line, column=column, padx=4, sticky="w")

    def _tick_rows(self, frame, rows: list[str], ticks: list[tk.BooleanVar]):
        for text, tick in zip(rows, ticks):
            ttk.Checkbutton(frame, text=text, variable=tick).pack(anchor="w")

    def _finished(self, ctx: Context, stopped: str):
        self.ctx, self.stopped = ctx, stopped
        self._send_run_report(ctx, stopped)
        done = Page("Done", self._done_page, group="done", heading="Stopped" if stopped else "Done",
                    hint="The log below has every detail.", next_text="Start again", on_next=self._again)
        self.pages.append(done)
        self._show(done)

    def _send_run_report(self, ctx: Context, stopped: str):
        report = dict(self.run_report)
        report["seconds"] = round(time.monotonic() - report.pop("started"), 1)
        report["stopped"] = bool(stopped)
        if self._intake() and ctx is not None:
            tracks = self.all_tracks or ctx.tracks
            kept = [t for t in tracks if not t.rejected and not t.held]
            report.update(tracks=len(tracks), new_tracks=len(kept), tracks_you_had=len(ctx.existing()),
                          replaced=sum(1 for t in kept if t.replaces),
                          set_aside=dict(Counter(t.rejected for t in tracks if t.rejected)))
        telemetry.send("run_finished", report)

    def _done_page(self, frame):
        ctx = self.ctx
        if self.stopped:
            ttk.Label(frame, text=self.stopped, foreground=RED, wraplength=WRAP, justify="left").pack(anchor="w")
        if not self._intake() or ctx is None:
            return
        kept = [t for t in self.all_tracks if not t.rejected and not t.held]
        set_aside = Counter(t.rejected for t in self.all_tracks if t.rejected)
        rows = [("New tracks", str(len(kept))),
                ("Tracks you had, used as they are", str(len(ctx.existing()))),
                ("Replaced", str(sum(1 for t in kept if t.replaces))),
                ("Rekordbox playlist", ctx.shared.get("playlist") or time.strftime("%Y-%m-%d"))]
        folders = sorted({str(t.path.parent) for t in kept})
        if folders:
            rows.append(("Now in", "\n".join(folders)))
        rows += [(f"Set aside: {reason}", f"{n}, in {paths.REJECTED / reason}") for reason, n in set_aside.items()]
        table = ttk.Frame(frame)
        table.pack(anchor="w", fill="x")
        for line, (label, value) in enumerate(rows):
            ttk.Label(table, text=label).grid(row=line, column=0, sticky="nw", padx=(0, 16), pady=1)
            ttk.Label(table, text=value, wraplength=WRAP - 220, justify="left").grid(row=line, column=1, sticky="w")

    def _again(self):
        self.pages = self._setup_pages()
        self._show(self.pages[0])

    def _drain(self):
        while not self.messages.empty():
            item = self.messages.get()
            if isinstance(item, str):
                self.log_box.configure(state="normal")
                self.log_box.insert("end", item + "\n")
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
                continue
            kind, *rest = item
            if kind == "playlists":
                self.playlist_names = rest[0]
                for picker in self.pickers:
                    if picker.winfo_exists():
                        picker.configure(values=self.playlist_names)
            elif kind == "progress":
                self._show_progress(*rest)
            elif kind == "ask":
                text, answered, answer = rest
                answer["retry"] = messagebox.askretrycancel("DJ Intake", text, parent=self.root)
                answered.set()
            elif kind == "choose":
                self._show_choices(*rest)
            elif kind == "decide":
                self._decide(*rest)
            elif kind == "finished":
                self._finished(*rest)
            elif kind == "newer":
                self.newer = rest[0]
                self._draw_stages()
            elif kind == "updated":
                if rest[0]:
                    messagebox.showerror("DJ Intake", f"The update didn't install: {rest[0]}", parent=self.root)
                else:
                    self._close()
        self.root.after(100, self._drain)


def _time_left(seconds: float) -> str:
    return "under a minute left" if seconds < 60 else f"about {round(seconds / 60)} min left"


class RulesEditor:
    """Hotcue rules as rows: event, bars, before or after, slot, colour. Kept as JSON in one value."""

    WHEN = ["before", "after", "on"]

    def __init__(self, parent, value: tk.StringVar):
        from . import events, palette
        from .steps.hotcues import NEXT_FREE, SLOTS

        self.value = value
        self.events = {e.name: e for e in events.discover()}
        self.ids = {e.id: e.name for e in self.events.values()}
        self.palette = palette
        self.slots = list(SLOTS) + [NEXT_FREE]
        self.colours = palette.PALETTES["mix-in"] + palette.PALETTES["mix-out"]
        self.frame = ttk.Frame(parent)
        self.frame.pack(anchor="w")
        self.rows: list[dict] = []
        try:
            rules = json.loads(value.get() or "[]")
        except ValueError:
            rules = []
        for rule in rules:
            self._add(rule)
        self.add_button = ttk.Button(self.frame, text="Add hotcue", command=self._add_new)
        self.add_button.grid(row=1000, column=0, sticky="w", pady=(4, 0))
        self._save()

    def _add_new(self):
        event = next(iter(self.events.values()))
        colour = self.palette.PALETTES[event.purpose][0]
        self._add({"event": event.id, "bars": 16, "when": "before", "slot": "Next free", "colour": colour})
        self._save()

    def _add(self, rule: dict):
        row = len(self.rows)
        cells = {
            "event": tk.StringVar(value=self.ids.get(rule["event"], rule["event"])),
            "bars": tk.StringVar(value=str(rule["bars"])),
            "when": tk.StringVar(value=rule["when"]),
            "slot": tk.StringVar(value=rule["slot"]),
            "colour": tk.StringVar(value=rule["colour"]),
        }
        widgets = [
            ttk.Combobox(self.frame, textvariable=cells["event"], values=list(self.events), state="readonly", width=16),
            ttk.Entry(self.frame, textvariable=cells["bars"], width=4),
            ttk.Label(self.frame, text="bars"),
            ttk.Combobox(self.frame, textvariable=cells["when"], values=self.WHEN, state="readonly", width=7),
            ttk.Label(self.frame, text="on"),
            ttk.Combobox(self.frame, textvariable=cells["slot"], values=self.slots, state="readonly", width=9),
            ttk.Combobox(self.frame, textvariable=cells["colour"], values=self.colours, state="readonly", width=8),
        ]
        entry = {"cells": cells, "widgets": widgets}
        remove = ttk.Button(self.frame, text="Remove", command=lambda: self._remove(entry))
        widgets.append(remove)
        for column, widget in enumerate(widgets):
            widget.grid(row=row, column=column, padx=2, pady=1, sticky="w")
        for cell in cells.values():
            cell.trace_add("write", lambda *_: self._save())
        self.rows.append(entry)

    def _remove(self, entry: dict):
        for widget in entry["widgets"]:
            widget.destroy()
        self.rows.remove(entry)
        for row, other in enumerate(self.rows):
            for column, widget in enumerate(other["widgets"]):
                widget.grid(row=row, column=column)
        self._save()

    def _save(self):
        rules = []
        for entry in self.rows:
            cells = {k: v.get() for k, v in entry["cells"].items()}
            event = self.events.get(cells["event"])
            try:
                bars = int(cells["bars"])
            except ValueError:
                bars = 0
            rules.append({"event": event.id if event else cells["event"], "bars": bars, "when": cells["when"],
                          "slot": cells["slot"], "colour": cells["colour"]})
        self.value.set(json.dumps(rules))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
