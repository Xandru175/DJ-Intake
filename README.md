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

## Spotify links

Spotify needs a developer app owned by a Premium account, and only reads playlists you own or
collaborate on. Create one at developer.spotify.com/dashboard with the redirect URI
`http://127.0.0.1:8888/callback` and the Web API ticked, then paste its client ID into the menu.
The first run opens the browser to sign in; after that it is remembered.

## Adding a genre

Add a module to `dj_intake/genres/` with a `Genre` subclass: an `id`, a `name`, an `order` and its
analysis values (BPM range, bars before the drop). It appears in the menu's genre picker; the
values are tuned in code only. Steps read the chosen genre from `ctx.genre`.
