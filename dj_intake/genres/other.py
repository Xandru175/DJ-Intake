from . import Genre


class Other(Genre):
    """Anything else with a steady beat. The range is just under one doubling, so a track fits it at one tempo only."""

    id = "other"
    name = "Other"
    order = 90
    bpm_min = 88
    bpm_max = 175
    cue_bars = 16
