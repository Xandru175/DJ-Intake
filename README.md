# DJ Intake

Takes finished Soulseek downloads and gets them into the music folder and rekordbox 6.

Run `Setup.bat` once: it installs everything, creates the Soulseek folders and points Nicotine+
at them (close Nicotine+ first). Then sign in to Nicotine+ with a Soulseek account of your own.

Run `DJ-Intake.bat`. Tick the steps you want, set their values, press Run. Settings are remembered
in `%APPDATA%\DJ-Intake\settings.json`.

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
