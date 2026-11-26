"""The menu: one row per step, a tick box, its settings, and a Run button."""

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import genres, paths, rekordbox
from .steps import Context, discover

SETTINGS_FILE = paths.SETTINGS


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


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.steps = discover()
        self.saved = load_saved()
        self.ticks: dict[str, tk.BooleanVar] = {}
        self.fields: dict[str, dict[str, tk.StringVar]] = {}
        self.messages: queue.Queue[str] = queue.Queue()
        # settings remembered per genre: {step id: {genre id: {key: value}}}
        self.by_genre: dict[str, dict] = {s.id: self.saved.get(s.id, {}).get("by_genre", {}) for s in self.steps}
        self.per_genre: list[tuple[str, object, tk.StringVar]] = []
        self.standalone_buttons: list[ttk.Button] = []

        root.title("DJ Intake")
        root.geometry(self.saved.get("window", "760x900"))
        root.protocol("WM_DELETE_WINDOW", self._close)

        # Run button and log stay fixed at the bottom; the steps scroll above them.
        bottom = ttk.Frame(root, padding=(12, 0, 12, 12))
        bottom.pack(side="bottom", fill="x")
        self.run_button = ttk.Button(bottom, text="Run", command=self.run)
        self.run_button.pack(anchor="e", pady=(8, 4))
        self.log_box = tk.Text(bottom, height=10, width=80, state="disabled")  # shown on the first Run

        frame = self._scroll_area(root)
        self.genres = genres.discover()
        self._add_genre(frame)
        self._add_work_folder(frame)
        for step in self.steps:
            if step.optional:
                self._add_row(frame, step)
        root.after(100, self._drain_log)

    def _close(self):
        if self.root.state() == "normal":  # a maximised or minimised size is not a preference
            save({"window": self.root.geometry()})
        self.root.destroy()

    def _scroll_area(self, root) -> ttk.Frame:
        holder = ttk.Frame(root)
        holder.pack(side="top", fill="both", expand=True)
        canvas = tk.Canvas(holder, highlightthickness=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(canvas, padding=12)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))

        def wheel(event):
            if canvas.winfo_containing(event.x_root, event.y_root) is not self.log_box:
                canvas.yview_scroll(int(-event.delta / 120), "units")

        root.bind_all("<MouseWheel>", wheel)
        return inner

    def _add_row(self, parent, step):
        saved = self.saved.get(step.id, {})
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=3)

        if step.standalone:
            self.ticks[step.id] = tk.BooleanVar(value=False)
            ttk.Label(row, text=step.title).pack(anchor="w")
            fields_frame = ttk.Frame(row)
            fields_frame.pack(fill="x")
            self.fields[step.id] = self._add_fields(fields_frame, step.id, step.settings, saved, step.built)
            button = ttk.Button(fields_frame, text="Run this", command=lambda: self.run(only=step))
            button.pack(anchor="w", padx=22, pady=(2, 0))
            Tooltip(button, step.description)
            self.standalone_buttons.append(button)
            return

        tick = tk.BooleanVar(value=saved.get("enabled", step.default_on) and step.built)
        self.ticks[step.id] = tick
        title = step.title if step.built else f"{step.title} (not built yet)"
        box = ttk.Checkbutton(row, text=title, variable=tick)
        box.pack(anchor="w")
        if not step.built:
            box.state(["disabled"])
        Tooltip(box, step.description)

        fields_frame = ttk.Frame(row)
        self.fields[step.id] = self._add_fields(fields_frame, step.id, step.settings, saved, step.built)

        def show_fields(*_):
            if tick.get():
                fields_frame.pack(fill="x")
            else:
                fields_frame.pack_forget()

        tick.trace_add("write", show_fields)
        show_fields()

    def _add_fields(self, parent, step_id: str, settings, saved: dict, enabled: bool) -> dict[str, tk.StringVar]:
        fields = {}
        for setting in settings:
            line = ttk.Frame(parent)
            line.pack(anchor="w", padx=22)
            if setting.kind not in ("tick", "rules"):
                ttk.Label(line, text=setting.label, width=22).pack(side="left")
            if setting.per_genre:
                saved_value = self.by_genre[step_id].get(self._genre().id, {}).get(setting.key, setting.default)
            else:
                saved_value = saved.get(setting.key, setting.default)
            value = tk.StringVar(value=str(saved_value))
            if setting.per_genre:
                self.per_genre.append((step_id, setting, value))
            if setting.kind == "rules":
                RulesEditor(line, value)
                fields[setting.key] = value
                continue
            if setting.kind == "tick":
                box = ttk.Checkbutton(line, text=setting.label, variable=value, onvalue="1", offvalue="0")
                box.pack(side="left")
                if not enabled:
                    box.state(["disabled"])
                fields[setting.key] = value
                continue
            if setting.kind == "playlist":
                self._playlist_picker(line, value)
                fields[setting.key] = value
                continue
            entry = ttk.Entry(line, textvariable=value, width=30 if setting.unit == "" else 8,
                              show="*" if setting.kind == "secret" else "")
            entry.pack(side="left")
            if not enabled:
                entry.state(["disabled"])
            if setting.kind in ("file", "folder"):
                ttk.Button(line, text="Browse", command=lambda v=value, k=setting.kind: self._browse(v, k)).pack(
                    side="left", padx=4)
            if setting.unit:
                ttk.Label(line, text=setting.unit).pack(side="left", padx=4)
            fields[setting.key] = value
        return fields

    def _playlist_picker(self, parent, value: tk.StringVar):
        """Your rekordbox playlists to pick from, or type a new name. Blank means today's date."""
        picker = ttk.Combobox(parent, textvariable=value, width=40, values=[])
        picker.pack(side="left")
        Tooltip(picker, "Pick a rekordbox playlist or type a new name. Left blank, it is named after the day.")

        def load():
            try:
                names = rekordbox.playlists()
            except Exception:  # no rekordbox: typing a name still works
                return
            self.messages.put(("playlists", picker, names))

        threading.Thread(target=load, daemon=True).start()

    def _add_genre(self, parent):
        names = [g.name for g in self.genres]
        saved = self.saved.get("genre", {}).get("id")
        chosen = next((g.name for g in self.genres if g.id == saved), names[0])
        line = ttk.Frame(parent)
        line.pack(fill="x", pady=(0, 10))
        ttk.Label(line, text="Genre of this batch", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.genre_name = tk.StringVar(value=chosen)
        self.shown_genre = next(g.id for g in self.genres if g.name == chosen)
        picker = ttk.Combobox(line, textvariable=self.genre_name, values=names, state="readonly", width=20)
        picker.pack(side="left", padx=8)
        picker.bind("<<ComboboxSelected>>", lambda _: self._switch_genre())

    def _add_work_folder(self, parent):
        line = ttk.Frame(parent)
        line.pack(fill="x", pady=(0, 10))
        ttk.Label(line, text="Downloads folder", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.work_folder = tk.StringVar(value=str(paths.ROOT))
        ttk.Entry(line, textvariable=self.work_folder, width=40).pack(side="left", padx=8)
        ttk.Button(line, text="Browse", command=lambda: self._browse(self.work_folder, "folder")).pack(side="left")
        Tooltip(line, "Where downloads land before they are checked and filed, with the wishlist and the rekordbox XML.")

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

    def _browse(self, value: tk.StringVar, kind: str):
        if kind == "folder":
            chosen = filedialog.askdirectory(initialdir=value.get() or None, mustexist=True)
        else:
            chosen = filedialog.askopenfilename(filetypes=[("Playlist CSV", "*.csv"), ("All files", "*.*")])
        if chosen:
            value.set(chosen)

    def _collect_settings(self) -> dict:
        self._remember_genre_values()
        data = {}
        for step in self.steps:
            values = {k: v.get() for k, v in self.fields.get(step.id, {}).items()}
            data[step.id] = {"enabled": self.ticks[step.id].get(), **values} if step.optional else {}
            if self.by_genre[step.id]:
                data[step.id]["by_genre"] = self.by_genre[step.id]
        data["genre"] = {"id": self._genre().id}
        data["work_folder"] = self.work_folder.get().strip() or str(paths.DEFAULT)
        return data

    def run(self, only=None):
        """Run the ticked steps, or only the standalone step whose button was pressed."""
        data = self._collect_settings()
        save(data)
        chosen = [only] if only else [s for s in self.steps if not s.standalone]
        problems = [f"{step.title}: {problem}" for step in chosen
                    if step.built and (only or not step.optional or data[step.id]["enabled"])
                    for problem in [step.check(data[step.id])] if problem]
        try:
            paths.use(Path(data["work_folder"]))
            paths.create()
        except OSError:
            problems.insert(0, f"Downloads folder can't be made: {data['work_folder']}")
        if problems:
            messagebox.showwarning("Before running", "\n".join(problems), parent=self.root)
            return
        if not self.log_box.winfo_manager():
            self.log_box.pack(fill="x")
        for button in [self.run_button] + self.standalone_buttons:
            button.state(["disabled"])
        threading.Thread(target=self._run_steps, args=(data, None, -1, only), daemon=True).start()

    def _run_steps(self, data: dict, ctx: Context | None = None, after: int = -1, only=None):
        """Run every ticked step (and every always-on one) whose order is after `after`, or only `only`."""
        if ctx is None:
            genre = next(g for g in self.genres if g.id == data["genre"]["id"])
            folders = {Path(v["folder"]) for v in data["file_into_library"].get("by_genre", {}).values()
                       if v.get("folder")}
            ctx = Context(tracks=[], log=self.messages.put, genre=genre, music_folders=sorted(folders),
                          ask=self._ask, choose=self._choose)
        try:
            for step in [only] if only else self.steps:
                if step.order <= after or not step.built:
                    continue
                if not only and (step.standalone or step.optional and not data[step.id]["enabled"]):
                    continue
                ctx.log(f"--- {step.title}")
                step.run(ctx, data[step.id])
            held = [t for t in ctx.tracks if t.held]
            if held:
                ctx.log(f"{len(held)} files held for your decision")
                self.messages.put(("decide", data, ctx, held))
                return
            ctx.log("Done")
        except Exception as error:  # surface any step failure in the log, keep the window alive
            ctx.log(f"Stopped: {error}")
        self.messages.put(None)

    def _decide(self, data: dict, ctx: Context, held: list):
        """Ask which held files to keep, grouped by the check that held them, then finish the run."""
        window, frame = self._question_window("Check these files")
        checks = {s.id: s for s in self.steps}
        keep = {}
        for check_id in dict.fromkeys(t.held_by for t in held):
            group = [t for t in held if t.held_by == check_id]
            check = checks[check_id]
            self._heading(frame, f"{check.hold_title} ({len(group)})", check.hold_hint)
            names = [f"{track.path.name}  ({track.held})" for track in group]
            if check.hold_options:  # a choice per file, the first one picked
                keep.update(zip((t.path for t in group), self._option_rows(frame, names, check.hold_options)))
                continue
            for track, name in zip(group, names):
                keep[track.path] = tk.BooleanVar(value=False)
                ttk.Checkbutton(frame, text=name, variable=keep[track.path]).pack(anchor="w")

        def finish():
            for track in held:
                checks[track.held_by].decided(track, keep[track.path].get())
                track.held = track.held_by = None
            window.destroy()
            ctx.tracks = held
            ctx.log(f"Decided {len(held)} files")
            collect = next(s for s in self.steps if s.id == "collect")
            threading.Thread(target=self._run_steps, args=(data, ctx, collect.order), daemon=True).start()

        ttk.Button(frame, text="Done", command=finish).pack(anchor="e", pady=(12, 0))
        window.protocol("WM_DELETE_WINDOW", finish)

    def _question_window(self, title: str):
        """A window over the menu for things to decide, which scrolls once its rows outgrow the screen."""
        window = tk.Toplevel(self.root)
        window.title(title)
        window.transient(self.root)
        window.grab_set()
        canvas = tk.Canvas(window, highlightthickness=0)
        bar = ttk.Scrollbar(window, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        frame = ttk.Frame(canvas, padding=12)
        canvas.create_window((0, 0), window=frame, anchor="nw")

        def fit(_):
            tallest = int(window.winfo_screenheight() * 0.7)
            canvas.configure(scrollregion=canvas.bbox("all"), width=frame.winfo_reqwidth(),
                             height=min(frame.winfo_reqheight(), tallest))

        frame.bind("<Configure>", fit)
        window.bind("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
                    if frame.winfo_reqheight() > canvas.winfo_height() else None)
        return window, frame

    def _heading(self, frame, title: str, hint: str):
        ttk.Label(frame, text=title, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 0))
        ttk.Label(frame, text=hint, foreground="gray", wraplength=760, justify="left").pack(anchor="w", pady=(0, 2))

    def _option_rows(self, frame, rows: list[str], options) -> list[tk.StringVar]:
        """One line per row with its choices side by side, the first one picked, and a line that sets them all."""
        grid = ttk.Frame(frame)
        grid.pack(anchor="w", fill="x")
        picked = [tk.StringVar(value=options[0]) for _ in rows]
        if len(rows) > 1:
            ttk.Label(grid, text="All of them", foreground="gray").grid(row=0, column=0, sticky="w")
            for column, option in enumerate(options, 1):
                ttk.Button(grid, text=option, command=lambda o=option: [value.set(o) for value in picked]).grid(
                    row=0, column=column, padx=4, pady=(0, 4), sticky="w")
        for line, (text, value) in enumerate(zip(rows, picked), 1):
            ttk.Label(grid, text=text, wraplength=480, justify="left").grid(row=line, column=0, sticky="w", pady=1)
            for column, option in enumerate(options, 1):
                ttk.Radiobutton(grid, text=option, value=option, variable=value).grid(
                    row=line, column=column, padx=4, sticky="w")
        return picked

    def _choose(self, heading: str, hint: str, rows: list[str], options) -> list[str]:
        """Called from the run's thread: shows the rows to decide on the window's thread and waits for the answers."""
        answered, answer = threading.Event(), {}
        self.messages.put(("choose", heading, hint, rows, options, answered, answer))
        answered.wait()
        return answer["picked"]

    def _show_choices(self, heading: str, hint: str, rows: list[str], options, answered, answer):
        window, frame = self._question_window("DJ Intake")
        self._heading(frame, f"{heading} ({len(rows)})", hint)
        picked = self._option_rows(frame, rows, options)

        def finish():
            answer["picked"] = [value.get() for value in picked]
            window.destroy()
            answered.set()

        ttk.Button(frame, text="Done", command=finish).pack(anchor="e", pady=(12, 0))
        window.protocol("WM_DELETE_WINDOW", finish)

    def _ask(self, text: str) -> bool:
        """Called from the run's thread: shows the question on the window's thread and waits for the answer."""
        answered, answer = threading.Event(), {}
        self.messages.put(("ask", text, answered, answer))
        answered.wait()
        return answer["retry"]

    def _drain_log(self):
        while not self.messages.empty():
            line = self.messages.get()
            if line is None:
                for button in [self.run_button] + self.standalone_buttons:
                    button.state(["!disabled"])
                continue
            if isinstance(line, tuple) and line[0] == "playlists":
                line[1].configure(values=line[2])
                continue
            if isinstance(line, tuple) and line[0] == "ask":
                _, text, answered, answer = line
                answer["retry"] = messagebox.askretrycancel("DJ Intake", text, parent=self.root)
                answered.set()
                continue
            if isinstance(line, tuple) and line[0] == "choose":
                self._show_choices(*line[1:])
                continue
            if isinstance(line, tuple):
                self._decide(*line[1:])
                continue
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(100, self._drain_log)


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


class Tooltip:
    """A step's description, shown while the pointer is over its tick box."""

    def __init__(self, widget, text: str):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)

    def show(self, _):
        if not self.text or self.tip:
            return
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 2
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, background="#ffffe0", relief="solid", borderwidth=1,
                 padx=6, pady=3, wraplength=420, justify="left").pack()

    def hide(self, _):
        if self.tip:
            self.tip.destroy()
            self.tip = None


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
