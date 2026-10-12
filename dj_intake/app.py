"""The menu: one row per step, a tick box, its settings, and a Run button."""

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from . import genres
from .steps import Context, discover

SETTINGS_FILE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "settings.json"


def load_saved() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.steps = discover()
        self.saved = load_saved()
        self.ticks: dict[str, tk.BooleanVar] = {}
        self.fields: dict[str, dict[str, tk.StringVar]] = {}
        self.messages: queue.Queue[str] = queue.Queue()

        root.title("DJ Intake")
        root.geometry("760x900")

        # Run button and log stay fixed at the bottom; the steps scroll above them.
        bottom = ttk.Frame(root, padding=(12, 0, 12, 12))
        bottom.pack(side="bottom", fill="x")
        self.run_button = ttk.Button(bottom, text="Run", command=self.run)
        self.run_button.pack(anchor="e", pady=(8, 4))
        self.log_box = tk.Text(bottom, height=10, width=80, state="disabled")  # shown on the first Run

        frame = self._scroll_area(root)
        self.genres = genres.discover()
        self._add_genre(frame)
        for step in self.steps:
            self._add_row(frame, step)
        root.after(100, self._drain_log)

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

        tick = tk.BooleanVar(value=saved.get("enabled", step.default_on) and step.built)
        self.ticks[step.id] = tick
        title = step.title if step.built else f"{step.title} (not built yet)"
        box = ttk.Checkbutton(row, text=title, variable=tick)
        box.pack(anchor="w")
        if not step.built:
            box.state(["disabled"])
        ttk.Label(row, text=step.description, foreground="gray").pack(anchor="w", padx=22)

        self.fields[step.id] = self._add_fields(row, step.settings, saved, step.built)

    def _add_fields(self, parent, settings, saved: dict, enabled: bool) -> dict[str, tk.StringVar]:
        fields = {}
        for setting in settings:
            line = ttk.Frame(parent)
            line.pack(anchor="w", padx=22)
            if setting.kind != "tick":
                ttk.Label(line, text=setting.label, width=22).pack(side="left")
            value = tk.StringVar(value=str(saved.get(setting.key, setting.default)))
            if setting.kind == "tick":
                box = ttk.Checkbutton(line, text=setting.label, variable=value, onvalue="1", offvalue="0")
                box.pack(side="left")
                if not enabled:
                    box.state(["disabled"])
                fields[setting.key] = value
                continue
            entry = ttk.Entry(line, textvariable=value, width=30 if setting.unit == "" else 8,
                              show="*" if setting.kind == "secret" else "")
            entry.pack(side="left")
            if not enabled:
                entry.state(["disabled"])
            if setting.kind == "file":
                ttk.Button(line, text="Browse", command=lambda v=value: self._browse(v)).pack(side="left", padx=4)
            if setting.unit:
                ttk.Label(line, text=setting.unit).pack(side="left", padx=4)
            fields[setting.key] = value
        return fields

    def _add_genre(self, parent):
        saved = self.saved.get("genre", {})
        self.genre_values = saved.get("values", {})  # every genre's settings, kept when switching
        names = [g.name for g in self.genres]
        chosen = next((g.name for g in self.genres if g.id == saved.get("id")), names[0])
        line = ttk.Frame(parent)
        line.pack(fill="x", pady=(0, 6))
        ttk.Label(line, text="Genre of this batch", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.genre_name = tk.StringVar(value=chosen)
        picker = ttk.Combobox(line, textvariable=self.genre_name, values=names, state="readonly", width=20)
        picker.pack(side="left", padx=8)
        picker.bind("<<ComboboxSelected>>", lambda _: self._show_genre())
        self.genre_frame = ttk.Frame(parent)
        self.genre_frame.pack(fill="x", pady=(0, 8))
        self.genre_fields = {}
        self._show_genre()

    def _genre(self):
        return next(g for g in self.genres if g.name == self.genre_name.get())

    def _show_genre(self):
        if self.genre_fields:
            self.genre_values[self._shown_genre] = {k: v.get() for k, v in self.genre_fields.items()}
        for child in self.genre_frame.winfo_children():
            child.destroy()
        genre = self._genre()
        self._shown_genre = genre.id
        self.genre_fields = self._add_fields(self.genre_frame, genre.settings, self.genre_values.get(genre.id, {}), True)

    def _browse(self, value: tk.StringVar):
        chosen = filedialog.askopenfilename(filetypes=[("Playlist CSV", "*.csv"), ("All files", "*.*")])
        if chosen:
            value.set(chosen)

    def _collect_settings(self) -> dict:
        data = {}
        for step in self.steps:
            values = {k: v.get() for k, v in self.fields[step.id].items()}
            data[step.id] = {"enabled": self.ticks[step.id].get(), **values}
        genre = self._genre()
        self.genre_values[genre.id] = {k: v.get() for k, v in self.genre_fields.items()}
        data["genre"] = {"id": genre.id, "values": self.genre_values}
        return data

    def run(self):
        data = self._collect_settings()
        save(data)
        if not self.log_box.winfo_manager():
            self.log_box.pack(fill="x")
        self.run_button.state(["disabled"])
        threading.Thread(target=self._run_steps, args=(data,), daemon=True).start()

    def _run_steps(self, data: dict):
        genre = next(g for g in self.genres if g.id == data["genre"]["id"])
        ctx = Context(tracks=[], log=self.messages.put, genre=genre,
                      genre_values=data["genre"]["values"][genre.id])
        try:
            for step in self.steps:
                if not (step.built and data[step.id]["enabled"]):
                    continue
                ctx.log(f"--- {step.title}")
                step.run(ctx, data[step.id])
            ctx.log("Done")
        except Exception as error:  # surface any step failure in the log, keep the window alive
            ctx.log(f"Stopped: {error}")
        finally:
            self.messages.put(None)

    def _drain_log(self):
        while not self.messages.empty():
            line = self.messages.get()
            if line is None:
                self.run_button.state(["!disabled"])
                continue
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(100, self._drain_log)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
