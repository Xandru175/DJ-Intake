# DJ Intake

Takes a playlist link, downloads the tracks you do not have from Soulseek, and gets them into the
music folder and rekordbox 6.

## Getting it

1. Install Python 3.12 from python.org, ticking "Add python.exe to PATH" on Windows.
2. Download the newest `DJ-Intake-<version>.zip` from the releases page and unzip it anywhere.
3. Run `Setup.bat` in that folder (on a Mac, `Setup.command`).

On a Mac, use `.command` wherever this page says `.bat`. The first time, macOS blocks
`Setup.command` because it was downloaded: right-click it, choose Open, then Open again. Setup
clears that block for everything else in the folder.

When a new version is out, the list on the left of the app offers it with an Update button.

## Using it

Run `Setup.bat` once: it installs everything, including slskd (the Soulseek client the intake
downloads with), and creates the downloads folder in your Music folder. The guide's Downloads
folder field moves it.

Run `DJ-Intake.bat`. It walks you through one page at a time: what you want to do, where the
tracks come from, which rekordbox playlist they go in, the genre and folders, downloading, then a
page for each extra (names and tags, beatgrid, hotcues, music folder, gain), each with Do this or
Skip this. Ready to go shows every answer on one page, with a Fix button for anything missing,
then Start. Questions the run has, and files held for your decision, come up as pages of their
own, one at a time; Done says what landed where.

Back, or a page name in the list on the left, goes back to any page you have passed. Every answer
is remembered in `%APPDATA%\DJ-Intake\settings.json`, and Same as last time on the first page
goes straight to Ready to go with them.

For downloads, pick any Soulseek name and password: a new name makes the account the first time.
If Windows asks whether slskd may use the network, allow it. If rekordbox is open, the run asks you
to quit it first.

The first page also offers Hotcues on a rekordbox playlist: it places hotcues by your Hotcues rules
on tracks already in rekordbox. And Drop-matched gain: it sets rekordbox's gain on the whole
collection, or one playlist, so every drop plays at the same level, leaving any gain you set by hand.
And Fix off grids: it checks the beat grids rekordbox has, on the whole collection or one playlist,
and fixes the ones at half tempo, out of time or with bar one a beat out, leaving grids you set by
hand. Rekordbox can stay open while it checks; it asks you to quit it before it writes.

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

Add a module to `dj_intake/steps/` with a `Step` subclass: an `id`, a `title`, a `description`,
an `order` (where it runs in the chain) and any `settings`. It gets a page in the guide on next
launch, headed by its `question`. A setting with a `page` is asked on a page of its own (or on the
genre page, `GENRE_PAGE`); `needs` hides the page when another step is skipped. A `standalone` step
is offered as a job of its own on the first page, and `uses` adds the pages of steps whose settings
it reads. Steps not built yet live in `dj_intake/steps/planned.py` and show as skipped.

## Playlist links

Spotify, SoundCloud and Apple Music links need no account. Spotify and Apple Music only show the
first 100 or so tracks of a playlist, so split bigger ones. A SoundCloud profile link brings in that
profile's likes and reposts, leaving out DJ mixes. Any other source works as a CSV with artist and
title columns.

## Adding a genre

Add a module to `dj_intake/genres/` with a `Genre` subclass: an `id`, a `name`, an `order` and its
analysis values (BPM range, bars before the drop). It appears in the guide's genre picker; the
values are tuned in code only. Steps read the chosen genre from `ctx.genre`.

## Usage reports

DJ Intake sends anonymous usage reports to PostHog so it can be improved: a random ID made for this
install, the app version, the Windows version, which steps ran and how long they took, how many
tracks came in or were set aside, crash details, and drop-finder measurements of tracks whose
hotcues you set by hand (tempo, where the cues sit in bars, and what the music does at each
4-bar boundary). PostHog reads a rough location from your internet address.

It never sends track names, artists, playlists, your Soulseek name or password, or file paths.
`dj_intake/telemetry.py` and `dj_intake/drop_data.py` are the whole of it.

## Contributing

Fixes and new steps are welcome as pull requests. Fork the repository, make your change on a branch,
and open a pull request against `main` saying what it changes for a DJ. DJ Intake is not open source:
[LICENSE](LICENSE) lets you fork it only to contribute, and a merged change becomes part of DJ Intake.

## Releasing

`.venv\Scripts\python -m dj_intake.release 1.1.0 "What changed"` sets the version, commits, tags,
pushes, and makes the GitHub release with the zip. Every copy offers it the next time it opens, and
the release page counts the downloads.
