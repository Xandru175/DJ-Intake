import csv
from pathlib import Path

from . import Source

TITLE_HEADERS = ("track name", "title", "track", "name", "song")


class CsvFile(Source):
    name = "CSV file"

    def accepts(self, text: str) -> bool:
        return text.lower().endswith(".csv") and Path(text).is_file()

    def tracks(self, text: str) -> list[tuple[str, str]]:
        self.title = Path(text).stem
        with open(text, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            headers = {h.lower().strip(): h for h in reader.fieldnames or []}
            artist = next((headers[h] for h in headers if "artist" in h), None)
            title = next((headers[h] for h in TITLE_HEADERS if h in headers), None)
            if not artist or not title:
                raise ValueError(f"No artist and title columns in {Path(text).name}")
            return [(row[artist], row[title]) for row in reader if row[title]]
