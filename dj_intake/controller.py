"""Play rekordbox from an Xbox controller: a bumper flicks a deck's channel fader, a trigger cuts its bass.

    .venv\\Scripts\\python -m dj_intake.controller

rekordbox only takes outside control from MIDI devices, so this poses as one. It reads the controller and
sends each press as a MIDI message into a virtual MIDI port named PORT, which rekordbox lists as a
device, and it writes rekordbox the mapping that says which message moves what. The port is a Windows
MIDI Services loopback, made here through Microsoft's `midi` tool whenever it is missing, so it needs the
Windows MIDI Services Tools installed (https://aka.ms/midireleases).

Windows only: it reads the controller through XInput and sends through the Windows MIDI API.
"""

import csv
import ctypes
import io
import os
import subprocess
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from tkinter import ttk

from . import system

PORT = "DJ Intake Pad"  # the virtual MIDI port, and the device name rekordbox shows
PORT_ID = "DJINTAKEPAD"  # the loopback's fixed identifier in Windows, so it is the same device every time
MIDI_TOOL = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Windows MIDI Services" / "Tools" / "midi.exe"

# what each controller button flips, and on which deck: left hand is deck 1, right hand is deck 2
LAYOUT = {
    "LB": ("fader", 1),
    "RB": ("fader", 2),
    "LT": ("bass", 1),
    "RT": ("bass", 2),
}
TRIGGER_PRESSED = 0.5  # how far a trigger is pulled before it counts as a press, 0 to 1
POLLS_PER_SECOND = 250  # how often the controller is read; a press is sent within one read

# each control's rekordbox function, the MIDI controller number its deck 1 uses (deck 2 is the next one
# up), and the values sent for on and off. A fader is on when it is up; bass is on with the EQ at centre.
CONTROLS = {
    "fader": {"function": "ChannelFader", "comment": "CH Fader", "option": "", "number": 0x11, "on": 127, "off": 0},
    "bass": {"function": "EQLow", "comment": "EQ Low", "option": "Fast", "number": 0x21, "on": 64, "off": 0},
}
SHOWN = {"fader": ("Fader up", "Fader down"), "bass": ("Bass on", "Bass off")}
DECKS = 4  # the mapping covers every rekordbox deck, whatever LAYOUT uses
CONTROL_CHANGE = 0xB0  # MIDI status byte: a controller moved, on channel 1

BUTTONS = {"LB": 0x0100, "RB": 0x0200, "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
           "Up": 0x0001, "Down": 0x0002, "Left": 0x0004, "Right": 0x0008,
           "Start": 0x0010, "Back": 0x0020, "LS": 0x0040, "RS": 0x0080}


def message(control: str, deck: int, on: bool) -> tuple[int, int, int]:
    """The MIDI message that sets a deck's control on or off."""
    c = CONTROLS[control]
    return CONTROL_CHANGE, c["number"] + deck - 1, c["on"] if on else c["off"]


def mapping(device: str) -> str:
    """rekordbox's MIDI mapping file for the port: which message moves which fader or EQ."""
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\r\n")
    rows.writerow(["@file", 1, device])
    rows.writerow("#name,function,type,input,deck1,deck2,deck3,deck4,output,deck1,deck2,deck3,deck4,option,comment"
                  .split(","))
    for name, c in CONTROLS.items():
        inputs = ["%02X%02X" % message(name, deck, True)[:2] for deck in range(1, DECKS + 1)]
        rows.writerow([c["function"], c["function"], "KnobSlider", "", *inputs, "", "", "", "", "",
                       c["option"], c["comment"]])
    return out.getvalue()


def install_mapping() -> list[str]:
    """Write the mapping for each port rekordbox will see. Gives the names written, none if nothing changed.

    rekordbox reads its mappings as it opens, so a new one counts from its next start.
    """
    written = []
    folder = system.PIONEER / "rekordbox6" / "MidiMappings"
    if not folder.exists():
        return written
    for name in ports(inputs=True):
        path, text = folder / f"{name}.midi.csv", mapping(name).encode("ascii")
        if not path.exists() or path.read_bytes() != text:
            path.write_bytes(text)
            written.append(name)
    return written


# ----- the virtual MIDI port, through the Windows MIDI API

class _OutCaps(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("wTechnology", wintypes.WORD), ("wVoices", wintypes.WORD),
                ("wNotes", wintypes.WORD), ("wChannelMask", wintypes.WORD), ("dwSupport", wintypes.DWORD)]


class _InCaps(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]


def _all_ports(inputs: bool) -> list[str]:
    winmm = ctypes.WinDLL("winmm")
    count, read, caps = ((winmm.midiInGetNumDevs, winmm.midiInGetDevCapsW, _InCaps) if inputs else
                         (winmm.midiOutGetNumDevs, winmm.midiOutGetDevCapsW, _OutCaps))
    names = []
    for index in range(count()):
        found = caps()
        names.append(found.szPname if read(index, ctypes.byref(found), ctypes.sizeof(found)) == 0 else "")
    return names


def ports(inputs: bool = False) -> list[str]:
    """The names of our MIDI ports. A loopback pair shows as two, "... (A)" and "... (B)"."""
    return sorted(name for name in _all_ports(inputs) if name.startswith(PORT))


def make_port() -> bool:
    """Ask Windows for the loopback pair. It lasts until Windows restarts, so this runs whenever it is missing."""
    if not MIDI_TOOL.exists():
        return False
    made = subprocess.run([str(MIDI_TOOL), "loopback", "create", "--root-name", PORT, "--unique-identifier", PORT_ID],
                          capture_output=True, **system.quiet(False))
    return made.returncode == 0


class Port:
    """The sending end of the virtual MIDI port. It opens when the port is there and reopens if it drops."""

    def __init__(self):
        self.winmm = ctypes.WinDLL("winmm")
        self.winmm.midiOutOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.c_void_p,
                                           ctypes.c_void_p, wintypes.DWORD]
        self.winmm.midiOutShortMsg.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.winmm.midiOutClose.argtypes = [wintypes.HANDLE]
        self.handle = None

    def ready(self) -> bool:
        if self.handle is None:
            names = _all_ports(inputs=False)
            ours = ports()
            if ours:  # of a pair, send into (A): it comes out of (B), and rekordbox listens to both
                handle = wintypes.HANDLE()
                if self.winmm.midiOutOpen(ctypes.byref(handle), names.index(ours[0]), None, None, 0) == 0:
                    self.handle = handle
        return self.handle is not None

    def send(self, status: int, number: int, value: int) -> bool:
        if not self.ready():
            return False
        if self.winmm.midiOutShortMsg(self.handle, status | number << 8 | value << 16) != 0:
            self.close()
            return False
        return True

    def close(self):
        if self.handle is not None:
            self.winmm.midiOutClose(self.handle)
            self.handle = None


# ----- the controller, through XInput

class _Gamepad(ctypes.Structure):
    _fields_ = [("buttons", wintypes.WORD), ("left_trigger", ctypes.c_ubyte), ("right_trigger", ctypes.c_ubyte),
                ("left_x", ctypes.c_short), ("left_y", ctypes.c_short),
                ("right_x", ctypes.c_short), ("right_y", ctypes.c_short)]


class _State(ctypes.Structure):
    _fields_ = [("packet", wintypes.DWORD), ("gamepad", _Gamepad)]


class Pad:
    """The first Xbox controller that is connected."""

    def __init__(self):
        self.xinput = ctypes.WinDLL("xinput1_4")
        self.slot = 0

    def pressed(self) -> set[str] | None:
        """The buttons held right now, or None with no controller connected."""
        state = _State()
        if self.xinput.XInputGetState(self.slot, ctypes.byref(state)) != 0:
            for slot in range(4):
                if self.xinput.XInputGetState(slot, ctypes.byref(state)) == 0:
                    self.slot = slot
                    break
            else:
                return None
        pad = state.gamepad
        held = {name for name, bit in BUTTONS.items() if pad.buttons & bit}
        held |= {name for name, pull in (("LT", pad.left_trigger), ("RT", pad.right_trigger))
                 if pull / 255 >= TRIGGER_PRESSED}
        return held


# ----- presses to messages

class Bridge:
    """Turns button presses into fader and bass flips. It cannot read rekordbox, so it starts from faders
    up and bass on, and a control moved by hand since its last press takes one extra press to catch up."""

    def __init__(self, port: Port):
        self.port = port
        self.on = {target: True for target in LAYOUT.values()}
        self.held: set[str] = set()

    def press(self, button: str) -> None:
        target = LAYOUT.get(button)
        if target and self.port.send(*message(*target, not self.on[target])):
            self.on[target] = not self.on[target]

    def read(self, pressed: set[str]) -> None:
        for button in pressed - self.held:
            self.press(button)
        self.held = pressed


# ----- the window

class Window:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.port, self.pad = Port(), Pad()
        self.bridge = Bridge(self.port)
        self.connected = False
        self.port_ready = False
        self.new_mapping = False
        self.closing = threading.Event()

        root.title("DJ Intake controller")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._close)
        frame = ttk.Frame(root, padding=16)
        frame.pack()
        self.status = ttk.Label(frame, justify="left", wraplength=380)
        self.status.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))
        buttons = {target: button for button, target in LAYOUT.items()}
        self.labels = {}
        for deck in sorted({deck for _, deck in buttons}):
            ttk.Label(frame, text=f"Deck {deck}", font=(system.FONT, 11, "bold")).grid(
                row=deck, column=0, sticky="w", padx=(0, 16), pady=2)
            for column, control in enumerate(CONTROLS, 1):
                if (control, deck) in buttons:
                    label = ttk.Label(frame, width=20)
                    label.grid(row=deck, column=column, sticky="w", pady=2)
                    self.labels[control, deck] = (label, buttons[control, deck])
        threading.Thread(target=self._poll, daemon=True).start()
        self._draw()

    def _poll(self):
        checked = 0.0
        while not self.closing.is_set():
            if time.monotonic() - checked > 1:  # ports come and go rarely: look once a second
                checked = time.monotonic()
                self.port_ready = self.port.ready() or (make_port() and self.port.ready())
                if self.port_ready and install_mapping():
                    self.new_mapping = True
                if self.new_mapping:  # an open rekordbox has not read it; one opened from now on has
                    self.new_mapping = system.running("rekordbox")
            pressed = self.pad.pressed()
            self.connected = pressed is not None
            if self.connected:
                self.bridge.read(pressed)
            time.sleep(1 / POLLS_PER_SECOND if self.connected else 0.5)

    def _draw(self):
        if not self.port_ready:
            status = ("Windows could not make the MIDI port rekordbox listens to. Install the Windows MIDI "
                      "Services Tools from aka.ms/midireleases, then open this again.")
        elif self.new_mapping:
            status = "rekordbox learns the controller the next time it opens: close it and open it again."
        elif not self.connected:
            status = "No Xbox controller found. Plug it in or turn it on."
        else:
            status = "Controller connected."
        self.status.config(text=status)
        for target, (label, button) in self.labels.items():
            label.config(text=f"{button}:  {SHOWN[target[0]][0 if self.bridge.on[target] else 1]}")
        self.root.after(100, self._draw)

    def _close(self):
        self.closing.set()
        self.port.close()
        self.root.destroy()


def main():
    system.DATA.mkdir(parents=True, exist_ok=True)
    lock = open(system.DATA / "controller.lock", "w")  # two copies would flip everything twice
    if not system.lock(lock):
        return
    root = tk.Tk()
    Window(root)
    root.mainloop()


if __name__ == "__main__":
    main()
