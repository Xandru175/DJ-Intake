from . import Genre, Setting


class DrumAndBass(Genre):
    id = "dnb"
    name = "Drum & Bass"
    order = 10
    settings = [
        Setting("bpm_min", "Lowest BPM", 160, "BPM"),
        Setting("bpm_max", "Highest BPM", 180, "BPM"),
        Setting("cue_bars", "Hotcue before the drop", 16, "bars"),
    ]
