"""Downloads the wishlist's missing tracks from Soulseek into the downloads folder, then the run carries on.

Each track is searched, the best matching file is picked (lossless first, then MP3 320, from the
least busy person), and the next best is tried if one stalls or fails. Tracks not found stay in
the wishlist file to search by hand.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import PureWindowsPath

from . import Context, Setting, Step
from .. import audio, paths, requested, soulseek

SEARCH_SECONDS = 15  # how long each search collects answers
SEARCHES_AT_ONCE = 3
TRIES = 4  # files tried per track before giving up on it
QUEUE_SECONDS = 300  # give up on a file still waiting in someone's queue after this long
STALL_SECONDS = 120  # give up on a file that stops growing for this long
CHECK_SECONDS = 3  # how often download progress is read
REPORT_SECONDS = 30  # how often progress is logged
WAITING, DOWNLOADING, DONE, NOT_FOUND = "waiting", "downloading", "done", "not found"  # a track's line in the window
LOSSLESS = {"flac", "wav", "aiff", "aif"}
MIN_MP3_KBPS = 320
# versions only taken when the playlist asks for them by name
OTHER_VERSIONS = {"remix", "edit", "vip", "bootleg", "instrumental", "acapella", "rework", "flip", "refix",
                  "live", "radio", "clean", "dub", "rmx", "cover", "karaoke", "sped", "slowed", "mashup"}


class Download(Step):
    id = "download"
    title = "Download missing tracks"
    description = "Finds the playlist's missing tracks on Soulseek and downloads them."
    order = 7
    working = "Getting your tracks"
    needs = "wishlist"
    settings = [
        Setting("username", "Your Soulseek name", "", hint="Not needed"),
        Setting("password", "Your Soulseek password", "", kind="secret", hint="Not needed"),
    ]

    def check(self, values: dict) -> str:
        if bool(values["username"].strip()) != bool(values["password"]):
            return "Give both your Soulseek name and password, or neither."
        return ""

    def run(self, ctx: Context, values: dict) -> None:
        missing = ctx.shared.get("missing")
        if missing is None:
            ctx.log("Nothing to download: no playlist given")
            return
        waiting = _not_downloaded_yet(missing)
        if len(waiting) < len(missing):
            ctx.log(f"{len(missing) - len(waiting)} already downloaded, waiting to be filed")
        if not waiting:
            return
        ctx.log("Signing in to Soulseek")
        if values["username"].strip():
            soulseek.start(values["username"].strip(), values["password"])
        else:
            soulseek.start_own()
        ctx.log(f"Searching for {len(waiting)} tracks")
        jobs = [Job(artist, title) for artist, title in waiting]
        for job in jobs:
            ctx.show(job.name, WAITING)
        with ThreadPoolExecutor(SEARCHES_AT_ONCE) as pool:
            for job in jobs:
                pool.submit(job.find)
            _follow(ctx, jobs)
        got = [j for j in jobs if j.done]
        lost = [j for j in jobs if not j.done]
        ctx.log(f"Downloaded {len(got)} of {len(jobs)}")
        for job in lost:
            ctx.log(f"Not found: {job.name} ({job.why})")
        paths.WISHLIST.write_text("".join(f"{j.name}\n" for j in lost), encoding="utf-8")
        if lost:
            ctx.log(f"Tracks not found are left in {paths.WISHLIST}")


class Job:
    """One wanted track: its candidate files, best first, and the one downloading now."""

    def __init__(self, artist: str, title: str):
        self.artist, self.title = artist, title
        self.name = f"{artist} - {title}"
        self.candidates: list[dict] | None = None  # None until searched
        self.current: dict | None = None
        self.since = 0.0  # when the current file was queued, or last grew
        self.bytes = 0
        self.done = False
        self.why = ""

    @property
    def finished(self) -> bool:
        return self.done or (self.candidates is not None and not self.candidates and not self.current)

    @property
    def state(self) -> str:
        if self.done:
            return DONE
        return DOWNLOADING if self.current else NOT_FOUND if self.finished else WAITING

    def find(self) -> None:
        found = []
        try:
            for text in _queries(self.artist, self.title):
                found = _rank(soulseek.search(text, SEARCH_SECONDS), self.artist, self.title)
                if found:
                    break
        except Exception as error:  # one bad search must not stop the others
            self.why = f"search failed: {error}"
        if not found and not self.why:
            self.why = "no matching file"
        self.candidates = found[:TRIES]

    def next(self, ctx: Context) -> None:
        self.current = None
        if self.candidates:
            pick = self.candidates.pop(0)
            requested.note(pick["filename"], ctx.playlist(), self.artist, self.title)  # in case it lands after the run
            soulseek.download(pick["username"], pick["filename"], pick["size"])
            self.current, self.since, self.bytes = pick, time.time(), 0
            ctx.log(f"Downloading {self.name}: {PureWindowsPath(pick['filename']).name}")
        elif not self.why:
            self.why = "every file tried failed or stalled"

    def update(self, ctx: Context, transfers: dict) -> None:
        if not self.current:
            if self.candidates and not self.done:
                self.next(ctx)
            return
        transfer = transfers.get((self.current["username"], self.current["filename"]))
        state = (transfer or {}).get("state", "")
        if not transfer:
            if time.time() - self.since > QUEUE_SECONDS:  # never listed: slskd turned it away
                self.next(ctx)
        elif "Succeeded" in state:
            local = _local_file(self.current["filename"])
            if local:  # the tags step names it after this playlist track, whatever its own tags say
                ctx.shared.setdefault("downloaded", {})[str(local).lower()] = (self.artist, self.title)
            self.done, self.current = True, None
        elif "Completed" in state:  # errored, rejected, timed out or cancelled
            self.next(ctx)
        elif transfer.get("bytesTransferred", 0) > self.bytes:
            self.bytes, self.since = transfer["bytesTransferred"], time.time()
        elif time.time() - self.since > (STALL_SECONDS if self.bytes else QUEUE_SECONDS):
            soulseek.cancel(self.current["username"], transfer["id"])
            self.next(ctx)


def _follow(ctx: Context, jobs: list[Job]) -> None:
    """Start each track's download once it is searched, and watch until every one is in or given up on."""
    reported = time.time()
    while not all(j.finished for j in jobs):
        transfers = soulseek.downloads()
        for job in jobs:
            job.update(ctx, transfers)
            ctx.show(job.name, job.state)
        ctx.progress(sum(j.finished for j in jobs), len(jobs))
        if time.time() - reported > REPORT_SECONDS:
            reported = time.time()
            done = sum(j.done for j in jobs)
            going = sum(bool(j.current) for j in jobs)
            searching = sum(j.candidates is None for j in jobs)
            ctx.log(f"{done} downloaded, {going} downloading, {searching} still to search")
        time.sleep(CHECK_SECONDS)


def _local_file(remote: str):
    """Where slskd saved a finished download: its name, inside the uploader's folder name, newest first."""
    name = PureWindowsPath(remote).name
    found = sorted(paths.COMPLETE.rglob(name), key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


def _not_downloaded_yet(missing: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Leave out tracks already sitting in the downloads folder, such as ones held for a decision."""
    there = [_words(p.stem) for p in paths.COMPLETE.rglob("*") if p.is_file()] if paths.COMPLETE.is_dir() else []
    return [(a, t) for a, t in missing
            if not any(_title_words(t) <= words and _artist_matches(a, words) for words in there)]


def _queries(artist: str, title: str) -> list[str]:
    first = re.split(r",|&|\bx\b|\bfeat\b|\bft\b", artist.lower())[0]
    full = " ".join(dict.fromkeys(_word_list(first) + [w for w in _word_list(title) if w in _title_words(title)]))
    plain = audio.normalise(f"{first} {title}")
    return list(dict.fromkeys(q for q in (full, plain) if q))


def _rank(responses: list[dict], artist: str, title: str) -> list[dict]:
    """Files that match the track, best first: lossless, then MP3 320, then the least busy person."""
    wanted = _title_words(title)
    picks = []
    for response in responses:
        for file in response.get("files", []):
            remote = PureWindowsPath(file["filename"])
            ext = (file.get("extension") or remote.suffix.lstrip(".")).lower()
            if ext in LOSSLESS:
                quality = 2
            elif ext == "mp3" and (file.get("bitRate") or 0) >= MIN_MP3_KBPS and not file.get("isVariableBitRate"):
                quality = 1
            else:
                continue
            name = _words(remote.stem)
            if not wanted <= name or (name & OTHER_VERSIONS) - wanted:
                continue
            if not _artist_matches(artist, name | _words(remote.parent.name)):
                continue
            busy = (not response.get("hasFreeUploadSlot"), response.get("queueLength", 0),
                    -response.get("uploadSpeed", 0))
            picks.append(((-quality, *busy), {"username": response["username"],
                                              "filename": file["filename"], "size": file["size"]}))
    picks.sort(key=lambda p: p[0])
    return [p[1] for p in picks]


def _artist_matches(artist: str, words: set[str]) -> bool:
    names = [_words(n) for n in re.split(r",|&|\bx\b|\bfeat\.?|\bft\.?|\band\b", artist.lower())]
    return any(n and n <= words for n in names)


def _title_words(title: str) -> set[str]:
    title = re.sub(r"\b(feat|ft)\b\.?[^()\[\]]*", " ", title.lower())
    return _words(title) - {"original", "mix", "extended"}


def _words(text: str) -> set[str]:
    return set(_word_list(text))


def _word_list(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
