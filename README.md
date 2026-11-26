# DJ Intake

Takes a playlist link, downloads the tracks you do not have from Soulseek, and gets them into the
music folder and rekordbox 6.

Run `Setup.bat` once: it installs everything, including slskd (the Soulseek client the intake
downloads with), and creates the downloads folder in your Music folder. The menu's Downloads
folder field moves it.

Run `DJ-Intake.bat`. Tick the steps you want, set their values, press Run. For downloads, pick any
Soulseek name and password: a new name makes the account the first time. If Windows asks whether
slskd may use the network, allow it. Tracks go straight into rekordbox, in the playlist you name:
if rekordbox is open, the run asks you to quit it first. Settings are remembered in
`%APPDATA%\DJ-Intake\settings.json`.

## Tracks you already have

A playlist track you already have is never downloaded over yours. The run asks about each one:

- **Use mine** (the default): the rekordbox track you have goes in the playlist as it is.
- **Replace mine**: the new file becomes a new rekordbox track and takes the old one's place in
  every playlist and history. The old one leaves the collection with its cues, and its file moves
  to `Rejected\Replaced`. Nothing is deleted.
- **Keep both**: the new file is added beside yours, for when the match is a different version.

Tracks matched by name are asked about before anything downloads. A download that sounds the same
as a track you have under another name is asked about when the run ends.

## Music sync

`.venv\Scripts\python -m dj_intake.music_sync` makes the SSD a copy of the laptop: `F:\Music`
follows `Music\Library`, and rekordbox's database is copied to the SSD. A scheduled task runs it
every Monday. Nothing comes back from the SSD except on the first run, which fills the laptop. A
file the laptop no longer has moves to `F:\Music Removed`; nothing is deleted. A track you remove
from the rekordbox collection leaves both folders too, once you say yes to the list the run shows.
`--dry-run` shows what it would do. The module's header has the rules.

## Adding a step

Add a module to `dj_intake/steps/` with a `Step` subclass: an `id`, a `title`, a `description`,
an `order` (where it runs in the chain) and any `settings`. It appears in the menu on next launch.
Steps not built yet live in `dj_intake/steps/planned.py` and show greyed out.

## Playlist links

Spotify, SoundCloud and Apple Music links need no account. Spotify and Apple Music only show the
first 100 or so tracks of a playlist, so split bigger ones. Any other source works as a CSV with
artist and title columns.

## Adding a genre

Add a module to `dj_intake/genres/` with a `Genre` subclass: an `id`, a `name`, an `order` and its
analysis values (BPM range, bars before the drop). It appears in the menu's genre picker; the
values are tuned in code only. Steps read the chosen genre from `ctx.genre`.
