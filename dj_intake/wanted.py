"""Every track from every playlist the wishlist has read, kept as the trusted names for tagging."""

import json
import os
from pathlib import Path

FILE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "wanted.json"


def load() -> list[tuple[str, str]]:
    try:
        return [tuple(pair) for pair in json.loads(FILE.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return []


def remember(tracks: list[tuple[str, str]]) -> None:
    merged = list(dict.fromkeys(load() + [tuple(t) for t in tracks]))
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
