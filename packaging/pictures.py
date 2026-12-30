"""Draws the app's icon and the picture behind the Mac disk image. Run it after changing either; the files are committed.

    .venv\\Scripts\\python packaging/pictures.py      (needs Pillow)
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
BACK, CARD, TEXT, SOFT = "#15171c", "#22252d", "#f2f3f5", "#5b6270"
GO, WAVE, ON_GO = "#2fd6ae", "#6ea8ff", "#04261e"
FONTS = ("C:/Windows/Fonts/segoeui.ttf", "/System/Library/Fonts/Helvetica.ttc")
BOLD = ("C:/Windows/Fonts/seguisb.ttf", "/System/Library/Fonts/Helvetica.ttc")


def font(size: int, names=FONTS):
    return ImageFont.truetype(next(n for n in names if Path(n).exists()), size)


def icon() -> None:
    """A waveform that drops, with the green cue in front of it. The margin is the one Mac icons keep."""
    size = 1024
    image = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((92, 92, 932, 932), 190, fill=BACK)
    heights = [70, 95, 120, 100, 135, 300, 270, 310, 250]
    for i, height in enumerate(heights):
        x = 212 + i * 75
        draw.rounded_rectangle((x - 22, 512 - height, x + 22, 512 + height), 22, fill=GO if i == 4 else WAVE)
    image.save(HERE / "icon.png")
    image.save(HERE / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    image.save(HERE / "icon.icns")


def mac_window() -> None:
    """What to do, in the window the disk image opens. Light, since Finder writes the icons' names in black."""
    for scale, name in ((1, "mac-window.png"), (2, "mac-window@2x.png")):
        image = Image.new("RGB", (640 * scale, 560 * scale), "#f4f5f7")
        draw = ImageDraw.Draw(image)
        s = lambda *values: tuple(v * scale for v in values)
        draw.line(s(262, 150, 372, 150), fill=GO, width=8 * scale)
        draw.polygon([s(368, 132), s(396, 150), s(368, 168)], fill=GO)
        steps = [("1", "Drag DJ Intake onto Applications", ""),
                 ("2", "Open it from Applications", "Your Mac says it can't check it. Press Done."),
                 ("3", "Open System Settings, then Privacy & Security", "Scroll down and press Open Anyway. Only this once.")]
        for i, (number, text, more) in enumerate(steps):
            top = 268 + i * 88
            draw.rounded_rectangle(s(40, top, 600, top + 74), 14 * scale, fill="#ffffff", outline="#dfe2e8", width=scale)
            draw.ellipse(s(58, top + 20, 92, top + 54), fill=GO)
            draw.text(s(75, top + 37), number, font=font(17 * scale, BOLD), fill=ON_GO, anchor="mm")
            draw.text(s(110, top + (27 if more else 37)), text, font=font(17 * scale, BOLD), fill="#15171c", anchor="lm")
            draw.text(s(110, top + 50), more, font=font(14 * scale), fill=SOFT, anchor="lm")
        image.save(HERE / name)


icon()
mac_window()
