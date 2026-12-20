"""Check the Google Drive connection and show what AK can see.

Run from the project root (it only READS Drive and changes nothing):
    python scripts/check_drive.py

It prints what is missing in your .env, or, if everything is set, the PDFs found in
each category folder. File names must START with the book code, for example
"CS301 - Lecture 1.pdf" or "CS301_Midterm.pdf".
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.materials.categories import CATEGORY_LABELS
    from backend.materials.drive import DriveClient, DriveError, config_problems

    problems = config_problems(settings)
    if problems:
        print("Google Drive is not fully configured yet:")
        for problem in problems:
            print(f"  - {problem}")
        print("See the 'Google Drive' section in README.md.")
        return 1
    try:
        client = DriveClient.from_settings(settings)
        folders = client.check_folders()
        print("Connected to Google Drive. Folders found:")
        for category, name in folders.items():
            print(f"  {CATEGORY_LABELS[category]}: folder '{name}'")
        print()
        for category in folders:
            files = client.list_files(category)  # the whole folder tree, any format
            print(f"{CATEGORY_LABELS[category]}: {len(files)} file(s), including sub-folders")
            for file in files[:15]:
                print("    " + "/".join((*file.folders, file.name)))
            if len(files) > 15:
                print(f"    ... and {len(files) - 15} more")
    except DriveError as err:
        print(f"Drive error: {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())