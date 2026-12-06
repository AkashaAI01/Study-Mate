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

## Study materials (straight from Google Drive)

When someone asks for a book code, AK looks in your Google Drive folders and sends the
PDF. **There is nothing to add per group.** Any group where the owner switched AK ON
(`!ak on`) can request any file. Anyone who can see the Drive folders' contents through
AK is therefore decided by who is in those groups.

Categories (the only valid ones): `handouts`, `midterm_files`, `final_term_files`, `assignments`.

| Command | Drive folder it searches |
|---|---|
| `!notes CS301` | Menu: reply `1` Handouts, `2` Midterm Files, `3` Final Term Files (within 2 minutes) |
| `!handouts CS301` | Study Materials / Notes / Handouts |
| `!midterm files CS301` | Study Materials / Notes / Midterm Files |
| `!finalterm files CS301` | Study Materials / Notes / Final Term Files |
| `!assignments CS301` | Study Materials / Assignments (`!assignment` also works) |

**File names must START with the book code**: `CS301 - Lecture 1.pdf`, `CS301_Midterm.pdf`
or `CS301.pdf` all match `CS301`. `CS3010 - x.pdf` does not. A file you add or replace in
Drive is found within a minute. One request sends at most 5 files, and one person can make
3 file requests per minute. Files are copied to `storage/uploads` before sending (the only
folder the WhatsApp adapter may send from) and reused until the Drive file changes.

### Google Drive setup

You need **one** thing in `.env`: the ID or link of your `Study Materials` folder. AK finds
`Notes/Handouts`, `Notes/Midterm Files`, `Notes/Final Term Files` and `Assignments` inside
it by name. Then choose ONE way to sign in:

**Option A: API key (simplest).** The `Study Materials` folder must be shared as
*Anyone with the link: Viewer* (so anyone who gets the link can also read it).
1. Google Cloud Console: create or pick a project, then APIs & Services > Library > enable **Google Drive API**.
2. APIs & Services > Credentials > Create credentials > **API key**. Restrict it to the Drive API.
3. `.env`:
```
DRIVE_API_KEY=your-key
DRIVE_FOLDER_ID=https://drive.google.com/drive/folders/<your folder id>
```

**Option B: service account (private folders, recommended).**
1. Enable the Drive API as above. IAM & Admin > Service Accounts > Create. Open it > Keys > Add key > JSON.
2. Move the downloaded `.json` **outside the project folder** (for example `D:\secrets\drive.json`). Never commit it or paste it into chat.
3. In Drive, share the `Study Materials` folder with the service account's e-mail address as **Viewer**.
4. `.env`:
```
GOOGLE_SERVICE_ACCOUNT_FILE=D:\secrets\drive.json
DRIVE_FOLDER_ID=https://drive.google.com/drive/folders/<your folder id>
```
5. `python -m pip install -r requirements.txt` (adds `google-auth`).

(Optional: if your folders do not follow the `Study Materials/Notes/...` layout, set the
four `DRIVE_*_FOLDER_ID` values instead of `DRIVE_FOLDER_ID`.)

**Check it:** `python scripts/check_drive.py` lists what AK can see in each folder.
Then restart the backend. If Drive is not configured, the backend logs why when the first
message arrives, and people asking for notes are told the library is not connected.

### One-time cleanup of the old categories

The old types (`notes`, `assignment`, `past_paper`) are no longer valid in the database.
Remove their old records (PDF files on disk and everything in Google Drive stay untouched):

```powershell
python scripts/reset_material_categories.py            # dry run: only reports
python scripts/reset_material_categories.py --apply    # backs up the database first, then deletes
```

`!ask` still answers from PDFs added with `scripts/ingest_pdf.py` (those still use the
per-group list); the material commands above do not.