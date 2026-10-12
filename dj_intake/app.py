"""The menu: one row per step, a tick box, its settings, and a Run button."""

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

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
        frame = ttk.Frame(root, padding=12)
        frame.pack(fill="both", expand=True)

        for step in self.steps:
            self._add_row(frame, step)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 4))
        self.run_button = ttk.Button(buttons, text="Run", command=self.run)
        self.run_button.pack(side="right")

        self.log_box = tk.Text(frame, height=12, width=80, state="disabled")
        self.log_box.pack(fill="both", expand=True)
        root.after(100, self._drain_log)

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

        self.fields[step.id] = {}
        for setting in step.settings:
            line = ttk.Frame(row)
            line.pack(anchor="w", padx=22)
            ttk.Label(line, text=setting.label, width=18).pack(side="left")
            value = tk.StringVar(value=str(saved.get(setting.key, setting.default)))
            entry = ttk.Entry(line, textvariable=value, width=30 if setting.unit == "" else 8,
                              show="*" if setting.kind == "secret" else "")
            entry.pack(side="left")
            if not step.built:
                entry.state(["disabled"])
            if setting.kind == "file":
                ttk.Button(line, text="Browse", command=lambda v=value: self._browse(v)).pack(side="left", padx=4)
            if setting.unit:
                ttk.Label(line, text=setting.unit).pack(side="left", padx=4)
            self.fields[step.id][setting.key] = value

    def _browse(self, value: tk.StringVar):
        chosen = filedialog.askopenfilename(filetypes=[("Playlist CSV", "*.csv"), ("All files", "*.*")])
        if chosen:
            value.set(chosen)

    def _collect_settings(self) -> dict:
        data = {}
        for step in self.steps:
            values = {k: v.get() for k, v in self.fields[step.id].items()}
            data[step.id] = {"enabled": self.ticks[step.id].get(), **values}
        return data

    def run(self):
        data = self._collect_settings()
        save(data)
        self.run_button.state(["disabled"])
        threading.Thread(target=self._run_steps, args=(data,), daemon=True).start()

    def _run_steps(self, data: dict):
        ctx = Context(tracks=[], log=self.messages.put)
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
