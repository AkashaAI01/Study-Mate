# Study Mate (AK)

AK is a WhatsApp AI study assistant. This repository is built step by step.

## Setup (Windows PowerShell)

```powershell
cd D:\Study-Mate
.\env\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If activation is blocked:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

Copy `.env.example` to `.env` and adjust the values. Never commit `.env`.

## Run the app

```powershell
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000/docs for the API documentation.

## Run tests

```powershell
python -m pytest -v
```

## Run Ruff (lint)

```powershell
ruff check .
```

## Continuous integration

On every push to `main` and every pull request to `main`, GitHub Actions
installs dependencies, runs `ruff check .` and then `python -m pytest -v`.
The workflow fails if either step fails.

## AK AI Chat (separate from `!ask`)

`!ask` answers only from the group's approved notes. **AI Chat** is a normal
conversation with AK (English, Urdu, Roman Urdu).

| Who | Switch it on/off | Gets chat replies |
|---|---|---|
| Master Owner (`OWNER_NUMBER`) | yes | yes (even if not a group admin) |
| WhatsApp group admin | no | yes, when it is ON |
| Normal member | no | no |

* `!chat on` / `!chat off` — owner only, one setting **per group** (OFF by default).
* AK must also be ON in the group (`!ak on`).
* AI Chat uses the same `GroqGateway` and Groq settings as `!ask`.
* Conversation memory is kept in memory only (last 10 messages per person per group,
  forgotten after 30 minutes or on restart).

## Study materials

Categories (the only valid ones): `handouts`, `midterm_files`, `final_term_files`, `assignments`.

| Command | What it does |
|---|---|
| `!notes CS101` | Shows the menu (1 Handouts, 2 Midterm Files, 3 Final Term Files). Reply `1`, `2` or `3` within 2 minutes. |
| `!handouts CS101` | Handouts for that book code |
| `!midterm files CS101` | Midterm files |
| `!finalterm files CS101` | Final term files |
| `!assignments CS101` | Assignments (`!assignment` also works) |

A group only ever receives files that were mapped to it (table `material_groups`).
One request sends at most 5 files, and one person can make 3 file requests per minute.

Add a file by hand:

```powershell
python scripts/ingest_pdf.py --file notes.pdf --title "CS101 Lecture 1" --book-code CS101 --type handouts --group 1203...@g.us
```

### One-time cleanup of the old categories

The old types (`notes`, `assignment`, `past_paper`) are no longer valid. Remove their
records (the PDF files on disk and everything in Google Drive stay untouched):

```powershell
python scripts/reset_material_categories.py            # dry run: only reports
python scripts/reset_material_categories.py --apply    # backs up the database first, then deletes
```

The backup is written to `storage/backups/`. Only `materials` and `material_groups` rows
(and those materials' vectors in ChromaDB) are deleted.

## Google Drive

Existing structure (do not create new folders):

```
Study Materials/
    Notes/  Handouts/  Midterm Files/  Final Term Files/
    Assignments/
```

**One-time setup**

1. Google Cloud Console → create/select a project → **APIs & Services → Library** → enable **Google Drive API**.
2. **IAM & Admin → Service Accounts → Create** (no roles needed). Open it → **Keys → Add key → JSON**. A `.json` file downloads.
3. Move that file **outside the project folder**, for example `D:\secrets\study-mate-drive.json`. Never commit it and never paste it into chat.
4. Copy the service account's e-mail (`...@...iam.gserviceaccount.com`). In Google Drive, **share** the `Study Materials` folder with that e-mail as **Viewer** (sharing the parent covers the sub-folders).
5. Open each of the four folders in Drive; the folder ID is the last part of the URL (`https://drive.google.com/drive/folders/<FOLDER_ID>`).
6. Put these in `.env`:

```
GOOGLE_SERVICE_ACCOUNT_FILE=D:\secrets\study-mate-drive.json
DRIVE_HANDOUTS_FOLDER_ID=...
DRIVE_MIDTERM_FOLDER_ID=...
DRIVE_FINAL_TERM_FOLDER_ID=...
DRIVE_ASSIGNMENTS_FOLDER_ID=...
```

7. `python -m pip install -r requirements.txt` (adds `google-auth`).

**Use it**

```powershell
python scripts/sync_drive.py --check                              # tests config + connection, changes nothing
python scripts/sync_drive.py --group 1203...@g.us --dry-run       # shows what would be imported
python scripts/sync_drive.py --group 1203...@g.us                 # imports; only the listed groups get access
```

Name Drive files with the book code first: `CS101 - Lecture 1.pdf`. Files without a
code are skipped and reported. Running the sync again skips files already imported.
Drive access is read-only (`drive.readonly`).