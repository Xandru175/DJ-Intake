"""Fixed folders and files. Setup.bat creates the folders. Point Nicotine+ at COMPLETE and INCOMPLETE."""

from pathlib import Path

SOULSEEK = Path(r"F:\Soulseek")
COMPLETE = SOULSEEK / "Complete"  # Nicotine+ download folder; the intake picks up from here
INCOMPLETE = SOULSEEK / "Incomplete"  # Nicotine+ incomplete folder; never read by the intake
REJECTED = SOULSEEK / "Rejected"  # files you chose not to keep, one subfolder per reason
WISHLIST = SOULSEEK / "Wishlist.txt"  # playlist tracks not in the library yet
XML = SOULSEEK / "DJ-Intake.xml"  # what rekordbox imports

MUSIC = Path(r"F:\Music")  # accepted files land here
LIBRARY = [MUSIC]  # folders checked for tracks you already have
REKORDBOX_DB = Path(r"F:\PIONEER\Master\master.db")


def create() -> None:
    for folder in (COMPLETE, INCOMPLETE, REJECTED):
        folder.mkdir(parents=True, exist_ok=True)
        print(f"Folder ready: {folder}")


if __name__ == "__main__":
    create()
