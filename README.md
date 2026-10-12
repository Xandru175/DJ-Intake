# DJ Intake

Takes finished Soulseek downloads and gets them into the music folder and rekordbox 6.

Run `DJ-Intake.bat`. Tick the steps you want, set their values, press Run. Settings are remembered
in `%APPDATA%\DJ-Intake\settings.json`.

## Adding a step

Add a module to `dj_intake/steps/` with a `Step` subclass: an `id`, a `title`, a `description`,
an `order` (where it runs in the chain) and any `settings`. It appears in the menu on next launch.
Steps not built yet live in `dj_intake/steps/planned.py` and show greyed out.
