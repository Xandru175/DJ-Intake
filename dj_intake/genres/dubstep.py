from . import Genre, Setting


class Dubstep(Genre):
    id = "dubstep"
    name = "Dubstep"
    order = 20
    settings = [
        Setting("bpm_min", "Lowest BPM", 135, "BPM"),
        Setting("bpm_max", "Highest BPM", 150, "BPM"),
        Setting("cue_bars", "Hotcue before the drop", 16, "bars"),
    ]
