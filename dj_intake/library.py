"""Fingerprints and tags of everything in the music folder, cached between runs."""

import json
import os
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import audio, paths, system

CACHE = system.DATA / "library.jsonl"
AUDIO = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".alac", ".ogg"}
SKIP_PREFIX = "_"  # working folders such as _artwork_work
REPLACED = "Replaced"  # the rejects subfolder for files a new download took the place of


def describe(path: Path) -> dict:
    tags = audio.read_tags(path)
    stat = path.stat()
    record = {"path": str(path), "size": stat.st_size, "mtime": stat.st_mtime,
              "artist": tags["artist"], "title": tags["title"],
              "mix": audio.mix_tag(tags["title"], path.name), "fp": None, "duration": tags["duration"]}
    result = audio.fingerprint(path)
    if result:
        record["fp"], fp_duration = result
        record["duration"] = record["duration"] or fp_duration
    return record


class Library:
    """Everything already in your collection: the rekordbox collection plus the music folders."""

    def __init__(self, folders: list[Path], files: list[Path], names: dict[str, tuple[str, str]] | None = None):
        self.folders = folders
        self.extra_files = files
        self.names = names or {}  # path: (artist, title) as rekordbox shows it, often set by hand
        self.records: dict[str, dict] = {}
        self._index: dict[int, set[str]] = defaultdict(set)
        self._titles: dict[str, list] | None = None  # by normalised title, built on first lookup

    def refresh(self, log: Callable[[str], None]) -> None:
        cached = {}
        if CACHE.exists():
            for line in CACHE.read_text(encoding="utf-8").splitlines():
                record = json.loads(line)
                cached[record["path"]] = record
        todo = []
        for path in self._files():
            stat = path.stat()
            old = cached.get(str(path))
            if old and old["size"] == stat.st_size and old["mtime"] == stat.st_mtime:
                self._store(old)
            else:
                todo.append(path)
        if todo:
            log(f"Scanning {len(todo)} library files (first run takes a few minutes)")
            with ThreadPoolExecutor(8) as pool:
                for record in pool.map(describe, todo):
                    self._store(record)
        self._save()
        log(f"Library: {len(self.records)} tracks")

    def find_same(self, record: dict) -> str | None:
        """Path of a library track that is the same recording, if any."""
        if not record["fp"]:
            return None
        hits = Counter()
        for value in {v >> 12 for v in record["fp"]}:
            paths = self._index.get(value, ())
            if len(paths) < 40:  # values common to many tracks say nothing
                hits.update(paths)
        for path, count in hits.most_common(10):
            if count >= 20 and path != record["path"] and audio.same_recording(record, self.records[path]):
                return path
        return None

    def add(self, record: dict) -> None:
        self._store(record)
        with CACHE.open("a", encoding="utf-8") as out:
            out.write(json.dumps(record) + "\n")

    def moved(self, old: Path, new: Path) -> None:
        record = self.records.pop(str(old), None)
        if record:
            for value in {v >> 12 for v in record["fp"] or ()}:
                self._index[value].discard(str(old))
            record["path"] = str(new)
            self.add(record)

    def retire(self, old: Path) -> Path | None:
        """A file you replaced leaves the music folder for Rejected/Replaced. Nothing is deleted."""
        record = self.records.pop(str(old), None)
        if record:
            self._titles = None
            for value in {v >> 12 for v in record["fp"] or ()}:
                self._index[value].discard(str(old))
        if not old.is_file():
            return None
        folder = paths.REJECTED / REPLACED
        folder.mkdir(parents=True, exist_ok=True)
        return Path(shutil.move(old, paths.free_name(folder / old.name)))

    def find_name(self, artist: str, title: str) -> str | None:
        """Path of a library track with this title, in this version, by any of these artists, if any.
        A VIP or a remix is never the original: the playlist's version is the one that counts."""
        if self._titles is None:
            self._titles = defaultdict(list)
            for record in self.records.values():
                named = {(record["artist"], record["title"]), self.names.get(record["path"], ("", ""))}
                for lib_artist, lib_title in named:
                    if lib_title:
                        self._titles[audio.normalise(lib_title)].append(
                            (audio.normalise(lib_artist), audio.version(lib_title, Path(record["path"]).name),
                             record["path"]))
        artists = {audio.normalise(a) for a in artist.replace("&", ",").split(",")}
        wanted = audio.version(title)
        for lib_artist, lib_version, path in self._titles.get(audio.normalise(title), ()):
            if lib_version == wanted and any(a and a in lib_artist for a in artists):
                return path
        return None

    def _files(self):
        seen = set()
        for path in self.extra_files:
            if path.suffix.lower() in AUDIO and str(path).lower() not in seen:
                seen.add(str(path).lower())
                yield path
        for folder in self.folders:
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if not d.startswith(SKIP_PREFIX)]
                for name in files:
                    path = Path(root) / name
                    if path.suffix.lower() in AUDIO and str(path).lower() not in seen:
                        seen.add(str(path).lower())
                        yield path

    def _store(self, record: dict) -> None:
        self.records[record["path"]] = record
        self._titles = None
        if record["fp"]:
            for value in {v >> 12 for v in record["fp"]}:
                self._index[value].add(record["path"])

    def _save(self) -> None:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with CACHE.open("w", encoding="utf-8") as out:
            for record in self.records.values():
                out.write(json.dumps(record) + "\n")


def shared(ctx) -> Library:
    """One library index per run, shared by every step that needs it."""
    if "library" not in ctx.shared:
        from . import rekordbox

        try:
            files = rekordbox.collection()
        except Exception as error:  # no rekordbox installed: the music folders alone still work
            ctx.log(f"Could not read the rekordbox collection ({error}), checking the music folders only")
            files = {}
        library = Library(ctx.music_folders, list(files), {str(path): names for path, names in files.items()})
        library.refresh(ctx.log)
        ctx.shared["library"] = library
    return ctx.shared["library"]
