# Developing DJ Intake

## Running it from source

1. Install Python 3.12, ticking "Add python.exe to PATH" on Windows.
2. Run `Setup.bat` (on a Mac, `Setup.command`). It installs the packages, fpcalc and slskd, the Soulseek client.
3. Run `DJ-Intake.bat` (on a Mac, `DJ-Intake.command`).

`.venv\Scripts\python -m dj_intake.app --browser` opens the same page in the web browser.
Set `DJ_INTAKE_NO_REPORTS=1` while trying things, so tries do not count as installs.

## How it fits together

- `engine.py` holds the remembered answers, the run and its questions. It knows nothing of the window.
- `ui/index.html` is the window: one page that asks the engine for its state and draws it.
- `app.py` serves that page to this computer only, and opens it in a window of its own.
- `steps/` has one module per step. The run goes through them in order.
- Answers are kept in `%APPDATA%\DJ-Intake\settings.json`, on a Mac in `~/Library/Application Support/DJ-Intake`.

## The Soulseek name

Soulseek has no sign-up: a new name makes the account the first time it signs in. The app makes up a name and password
of its own, keeps them in `soulseek.json` beside the settings, and makes up another if Soulseek turns that one away.
Someone who gives their own under More uses that instead.

## The last step in rekordbox

Rekordbox makes a track's analysis files itself, and the volume and beat grid go in those. So a new track gets them only
once rekordbox has analysed it. The app says what to do, waits for rekordbox to be closed, and then writes them.
Tracks still waiting are kept in `unfinished.json`, so closing the app loses nothing.

## Tracks you already have

A playlist track you already have is never downloaded over yours. The run asks about each one:

- **Use mine** (the default): the rekordbox track you have goes in the playlist as it is.
- **Replace mine**: the new file takes the old one's place in every playlist and history, and the
  old file moves to `Rejected\Replaced`. Nothing is deleted.
  - A better copy of the same recording keeps your rekordbox track: cues, play count, rating,
    colour, comments and tags all stay. The cues move by the gap between the two files, and
    rekordbox analyses the new file the next time it opens the track.
  - A different version becomes a new rekordbox track, and the old one leaves the collection with
    its cues, which would not fit.
- **Keep both**: the new file is added beside yours, for when the match is a different version.

Tracks matched by name are asked about before anything downloads. A download that sounds the same
as a track you have under another name is asked about when the run ends.

## What you change

The app keeps every gain, beat grid and hotcue it sets in `%APPDATA%\DJ-Intake\made.json`. Fix what sounds
wrong in rekordbox as you play: each time the app opens, and before it writes to rekordbox, it notes what you
changed since in `your_changes.jsonl` beside it. `.venv\Scripts\python -m dj_intake.made` lists every value
that differs from the app's, to find what it gets wrong. The app never changes back what you changed.

## Music sync

`.venv\Scripts\python -m dj_intake.music_sync` makes the SSD a copy of the laptop: the SSD's
`Music` follows `Music\Library`, and rekordbox's database is copied to the SSD's `PIONEER\Master`.
The SSD is found on whatever drive letter it gets, by those two folders at its root. A scheduled
task runs it every Monday. Nothing comes back from the SSD except on the first run, which fills the
laptop. A file the laptop no longer has moves to `Music Removed` on the SSD; nothing is deleted. A track you remove
from the rekordbox collection leaves both folders too, once you say yes to the list the run shows.
`--dry-run` shows what it would do. The module's header has the rules.

## Adding a step

Add a module to `dj_intake/steps/` with a `Step` subclass: an `id`, a `title`, a `description`, what the window says while
it is `working`, an `order` (where it runs in the chain) and any `settings`. It gets a switch and its settings under More
on next launch. `needs` switches it off with another step, `rekordbox` leaves it out where there is no rekordbox, and a
`standalone` step is offered as a job of its own under Tracks already in rekordbox.

## Adding a genre

Add a module to `dj_intake/genres/` with a `Genre` subclass: an `id`, a `name`, an `order` and its analysis values (BPM
range, bars before the drop). It appears on the first page; the values are tuned in code only. Steps read the chosen
genre from `ctx.genre`.

## Playlist links

Each module in `dj_intake/sources/` reads one kind of link. Any other source works as a CSV with artist and title
columns.

## Releasing

`.venv\Scripts\python -m dj_intake.release 1.1.0 "What changed"` sets the version, commits, tags and pushes. The tag sets
off [release.yml](.github/workflows/release.yml), which builds the Windows and Mac downloads, installs and tries each one,
and only then makes the GitHub release. Every copy offers it the next time it opens.

An update normally brings only the `dj_intake` folder, a few hundred kilobytes. When `requirements.txt` or `packaging/`
changes, raise `RUNTIME` in `dj_intake/__init__.py`: that update brings the whole app.

To try a build without releasing it, push to the `try-build` branch. The files and pictures of each app running are on the
run's page for a week.

The download page is `docs/index.html`, served by GitHub Pages.

## Contributing

Fixes and new steps are welcome as pull requests. Fork the repository, make your change on a branch,
and open a pull request against `main` saying what it changes for a DJ. DJ Intake is not open source:
[LICENSE](LICENSE) lets you fork it only to contribute, and a merged change becomes part of DJ Intake.
