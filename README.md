# DJ Intake

Paste a playlist link. Get the tracks in rekordbox, ready to mix.

## [Get DJ Intake](https://xandru175.github.io/DJ-Intake/)

Press the link above, pick Windows or Mac, and open the file it gives you. There is no account to make.

1. Paste a link from Spotify, SoundCloud or Apple Music.
2. Pick what you want done: the same volume on every drop, beat grids, a hotcue before the drop.
3. Press Get my tracks, and follow what it says.

It works with rekordbox 6 and 7. Tracks you already have are never downloaded over yours, and nothing is ever deleted.

## Good to know

- Spotify and Apple Music only show the first 100 or so tracks of a playlist, so split bigger ones.
- A SoundCloud profile link brings in that profile's likes and reposts, leaving out DJ mixes.
- If Windows asks whether slskd may use the network, allow it: that is the part that downloads.
- More, at the top right, has everything else: which rekordbox playlist and folder the tracks go in, your own hotcue
  rules, and the same volume, beat grids and hotcues for tracks already in rekordbox.
- When a new version is out, the first page has an Update button.

## Usage reports

DJ Intake sends anonymous usage reports to PostHog so it can be improved: a random ID made for this
install, the app version, the system version, which steps ran and how long they took, how many
tracks came in or were set aside, crash details, and drop-finder measurements of tracks whose
hotcues you set by hand (tempo, where the cues sit in bars, and what the music does at each
4-bar boundary). PostHog reads a rough location from your internet address.

It never sends track names, artists, playlists, your Soulseek name or password, or file paths.
[telemetry.py](dj_intake/telemetry.py) and [drop_data.py](dj_intake/drop_data.py) are the whole of it.

## How it is built

[DEVELOPING.md](DEVELOPING.md) has how it works inside, running it from source, and how to add to it.
