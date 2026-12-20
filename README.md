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

## AK AI Chat: who AK talks to, and what it understands

**The rule:** AK *understands* every message in a group where AI Chat is ON, but it *answers* only
the **Master Owner** and that group's **WhatsApp admins**. An ordinary member never gets an AI reply,
however they ask: writing "AK", tagging AK, replying to AK, claiming to be the owner, or renaming
themselves. (The study commands such as `!notes`, `!ask` and `!help`, and warnings, still work for everyone.)

| Who | Switch AI Chat | Gets AI replies in a group | Private chat with AK |
|---|---|---|---|
| Master Owner (`OWNER_NUMBER`) | yes | yes | yes |
| Group admin (WhatsApp's own list) | yes, in their group | yes, in their group | no |
| Ordinary member | no | never | no |

* `!chat on` / `!chat off` / `!chat status`: owner and admins, one setting **per group** (off by default). AK must also be ON (`!ak on`).
* **Who is who is decided in code** (`backend/core/identity.py`) from WhatsApp's own sender IDs and member list.
  A display name, "I am the owner", a quoted or forwarded message, or an @mention can never grant anything.
  The owner can be changed only in `.env`, never from WhatsApp. If WhatsApp shows the owner only as a LID, AK
  still recognises them through the group's member list.
* **When AK answers** an authorized person: they say AK's name near the start of the message ("AK, ..."), tag AK,
  reply to one of AK's messages, or order a personal message ("@Ahmed isko birthday wish karo"). In the
  owner's private chat, every message.
* **How AK speaks to the owner:** "Akasha Boss" (`OWNER_CALL_NAME`), politely, with "aap". AK refuses to roast or
  insult the owner (a tagged owner, a reply to the owner's message, or the owner's name, checked in code before the AI is called).
* **Personal messages** (birthday wishes, friendly roasts, congratulations, appreciation, motivation): an authorized
  person tags a member or replies to their message. A tagged member does not gain any right to talk to AK.
  If AK does not know the member's name it tags them with @ (WhatsApp shows their own name).

### What AK remembers (privacy)
While AI Chat is ON, AK stores each message's text (or a placeholder such as `[image] caption`), who sent it,
the sender's WhatsApp profile name and the message ID, **never the pictures or audio themselves**.
Messages are deleted after `CHAT_RETENTION_DAYS` (7) and each chat keeps at most `CHAT_MAX_STORED_PER_CHAT` (200).
A group's memory is never used in another group or in the owner's private chat. `!chat off` stops the recording.
Tell your group that AK follows the conversation (the `!chat on` message says so).

### Pictures, stickers and voice notes
AK looks at or listens to a file **only when an authorized person asks about it**: reply to the file with
"AK, ...", or send the file with a caption addressed to AK (the owner's private chat needs no caption).
Files from ordinary members are only noted as a placeholder and never downloaded unless an admin asks.

* **Pictures and stickers** need a vision-capable model: run `python scripts/check_ai_models.py`, then
  `python scripts/check_ai_models.py --vision MODEL_NAME`, and put a working name in `GROQ_VISION_MODEL`.
  Images are shrunk to at most 1024 px first. Animated stickers are understood from up to 3 sampled frames,
  not as a full animation.
* **Voice notes** use Groq speech-to-text (`GROQ_STT_MODEL`, default `whisper-large-v3-turbo`). Urdu comes back in Urdu
  script; AK can explain it in Roman Urdu. Transcripts are not perfect, especially for mixed Urdu and English.
  Limits: `MAX_AUDIO_SECONDS` (300) and `MAX_AUDIO_MB` (20).
* The adapter keeps recent media for 15 minutes so it can fetch it on request; after an adapter restart, older files
  can no longer be opened. **Add `download_media` to `ADAPTER_ALLOW` in `.env`**, and restart the adapter.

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

**Folders are searched all the way down.** Each of the four category folders (Handouts, Midterm,
Final Term, Assignments) is searched completely: files directly inside it, inside course
folders, and inside folders nested to any depth. Nothing outside the category folder is ever
looked at, shortcuts are not followed, and a file that shows up in several places (or is an
identical copy) is sent once. Folders found are remembered, so a repeat search is one request
instead of one per level, and a folder you add, move or delete is noticed within a minute.
If you give a folder's ID in `.env`, AK never looks that folder up by name.

**A file belongs to a book code** if its own name STARTS with the code (`CS301 - Lecture 1.pdf`,
`CS301_Midterm.pdf` or `CS301.pdf` all match `CS301`), or if it sits anywhere inside a folder
whose name starts with the code (`CS301 - Databases/Midterm 2024.pdf`). `CS3010 - x.pdf` and a
folder called `CS3010` do not match `CS301`. A file you add or replace in
Drive is found within a minute. One person can make 3 file requests per minute. Files are
copied to `storage/uploads` before sending (the only folder the WhatsApp adapter may send
from) and reused until the Drive file changes.

**Ways to ask for files** (members and admins alike, in any group where AK is ON; no `!` needed):

| You write | Category |
|---|---|
| `CS101 midterm`, `CS101 midterm files`, `midterm CS101`, `midterm files CS101` | Midterm Files |
| `CS101 finalterm`, `CS101 finalterm files`, `finalterm CS101`, `finalterm files CS101` | Final Term Files |
| `CS101 handouts`, `handouts CS101` | Handouts |

`!midterm CS101`, `!finalterm files CS101`, `!handouts CS101` and `!assignments CS101` still work.
Any course code works (letters then digits: `CS101`, `MTH202`, `ACC311`), in any letter case, and
common spellings such as `mid-term`, `final term` or `handout` are understood. Only these short
forms start a search, so an ordinary chat message never does.

**Several books in one message**: `CS101 MTH101 ENG101 MCM101 midterm files` (up to 8 books; the
same works for finalterm, handouts and the `!` commands). AK first lists the files found for each
book, in the order you wrote them, and says *Not available.* for a book with no files. It then
sends the files of the books that have some, in the same order, in the usual batches of five, and
the closing message lists the books that were unavailable.

**Any file format works, not only PDF**: Word (`.doc`, `.docx`), Excel, PowerPoint, text, code
(`.cpp`, `.py`, ...), zip files and so on are found by the same book-code rule and sent with their
own name and extension. A Google Doc, Sheet or Slide in the folder is sent as `.docx`, `.xlsx` or
`.pptx` (other Google-only items such as forms are skipped). Files up to **60 MB** are sent
(`MAX_SEND_MB` in `.env`; the adapter's own limit is the same). Only PDFs are used for
answering `!ask` questions, and those still stop at `MAX_PDF_MB` (20).

**Files go out five at a time.** AK puts a ✅ on the request, says `⏳ Sending 5 of 11 file(s)
for MTH202 · Please wait...`, sends five files, then shows `✅ MTH202 · 5 files · 6 left` with two
buttons, **More 5 Files** and **Stop**. Tapping a button works exactly like typing `!more` or
`!stop` (plain `more` / `stop` also work, but only for the person whose list is waiting). Only
the person who asked can use the buttons, they stop working after 3 minutes, and a new
request replaces the old list. When the last file has been sent (2 files, 5 files or 12), AK
closes with a **FILES SHARED** message that tags the person and shows the course, the
category and how many files were shared. A list of 5 or fewer never shows the buttons.

### Reactions and buttons

* Every command AK understands gets an emoji on the member's message: **✅** when it worked,
  **❌** when it was refused (not allowed, wrong usage, book not found, ...). Ordinary chat
  messages, unknown commands and groups where AK is OFF get nothing.
* Both features need two adapter actions. **Add `react,send_buttons` to `ADAPTER_ALLOW` in
  `.env`** and restart the adapter. Without `react` there are simply no emojis; without
  `send_buttons` the same "X left" message is sent as plain text telling people to type `!more`
  or `!stop`, so nothing breaks.
* The buttons are WhatsApp "quick reply" buttons. Baileys has no official call for them, so the
  adapter builds the message itself (`sendButtons` in `adapters/baileys/src/actions.js`). If a
  future WhatsApp update stops showing them, remove `send_buttons` from `ADAPTER_ALLOW`.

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

### `!ask` (questions) also reads Google Drive

`!ask <book code> <question>`, for example `!ask CS301 what is a pointer?` (still switched on
per group by the owner with `!ask on`).

* AK reads the **handouts, midterm and final term** PDFs of that book code from Drive. The
  first question about a book reads its PDFs (it says so, and it can take a minute); later
  questions reuse what was read. If a file is replaced in Drive it is read again.
* The answer shows the file name and page. If the notes do not contain the answer, AK says so.
* **Assignments are never used to answer**, so AK does not give out assignment solutions.
* Scanned PDFs (pictures with no text) cannot be read; AK says so. `!handouts CS301` still sends them.
* If Drive is not set up, `!ask <question>` keeps using PDFs added by hand with
  `scripts/ingest_pdf.py` (the old per-group list).


## Sticker protection (auto-remove after 5 warnings)

`!sticker on` (admins) deletes every sticker and GIF in the group and warns the sender. Warnings
are counted **per member, per group**. The **5th warning removes the member** and the group is told
why. Admins and the owner are never warned or removed. `!resetwarn @member` clears a member's count.

**Manual warnings (owner and group admins):**

| Command | What it does |
|---|---|
| `!warn @member` | Give a warning (or reply to the member's message). The **3rd** warning removes them. |
| `!showwarn @member` | Show all of that member's warnings: stickers/GIFs, group status posts and `!warn`. |
| `!showallwarn` | List every member of the group who has warnings (most warnings first, up to 30). |

`!warn` has its own counter, separate from the sticker (5) and group status (2) counters.
Admins, the owner and AK itself cannot be warned.

* AK must be a group admin to delete and remove. If WhatsApp refuses the removal, AK tags the
  group admins asking them to remove the member by hand, and tries again on the member's next sticker.
* Group status posts (`!groupstatus on`) have their own, separate warning count: the **2nd warning**
  removes the member (same safety rules: AK must be a group admin, admins and the owner are exempt).
  Sticker warnings and group status warnings never add up together.

## Group timer (daily close and open)

Owner and group admins, per group, Pakistan time (`Asia/Karachi`):

| Command | What it does |
|---|---|
| `!grouptimer on` / `off` | Switch the timer on or off |
| `!grouptimer status` | Show the settings |
| `!grouptimer close 23:00` | Daily closing time (24-hour) |
| `!grouptimer open 07:00` | Daily opening time |

* Defaults are 23:00 and 07:00. Settings are saved in the database and survive restarts.
* A background scheduler checks every minute (APScheduler). It closes or opens a group when the
  group's state differs from what it should be, so a restart or a missed minute never skips a
  close or open, and a manual `!open` during the night is respected until the next scheduled change.
* Switching the timer on, or changing a time, never opens or closes the group immediately.
* AK must be a group admin. If closing or opening fails 3 times, AK tags the admins once.
* `!close` and `!open` still work as before. Set `SCHEDULER_ENABLED=false` in `.env` to switch the scheduler off.
* On Windows the time-zone data comes from the `tzdata` package (already in `requirements.txt`).

## Announcements: `!tagall <text>`

Owner and group admins. AK posts a bold **IMPORTANT Announcement** heading and your text
exactly as written, and notifies **every member except itself** through hidden mentions: no
names or phone numbers appear. One announcement per group per minute, up to 3,900 characters.

This needs the adapter restarted after updating (`adapters/baileys/src/actions.js` changed).
Hidden mentions are supported by the Baileys library; whether WhatsApp rings every member's
phone can only be confirmed by trying it in a real group.