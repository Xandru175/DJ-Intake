"""Steps shown in the menu but not built yet. Each moves to its own module when built."""

from . import Setting, Step


class Planned(Step):
    built = False


class Quality(Planned):
    id = "quality"
    title = "Reject fake 320s"
    description = "Sends re-encoded low-quality files to a reject folder."
    order = 20
    settings = [Setting("cutoff", "Lowest real cutoff", 19, "kHz")]


class Duplicates(Planned):
    id = "duplicates"
    title = "Skip tracks I already have"
    description = "Matches by sound against the music folder."
    order = 30


class Tags(Planned):
    id = "tags"
    title = "Fix names and tags"
    description = "From Spotify, then the audio fingerprint, then the filename."
    order = 40


class Loudness(Planned):
    id = "loudness"
    title = "Normalise loudness"
    description = "Sets every file to the same level, so the trim never needs touching."
    order = 50
    settings = [Setting("offset", "Below auto gain", 3, "dB")]


class Beatgrid(Planned):
    id = "beatgrid"
    title = "Beatgrid and BPM"
    description = "One fixed tempo, first downbeat on bar one."
    order = 60


class Hotcue(Planned):
    id = "hotcue"
    title = "Hotcue before the drop"
    description = "Flags the ones it is unsure of with a colour."
    order = 70
    settings = [Setting("bars", "Before the drop", 16, "bars")]


class Rekordbox(Planned):
    id = "rekordbox"
    title = "Rekordbox XML"
    description = "Writes grid, cues and playlist for one import in rekordbox."
    order = 90
    settings = [Setting("playlist", "Playlist", "")]
