"""!solve gdb / !solve assignment: find the task, solve it in the background, send the files."""

import hashlib
import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from backend.agent.llm import LLMError
from backend.config import Settings
from backend.materials.drive import DriveError
from backend.solver import documents
from backend.solver.engine import Solver
from backend.solver.reader import ReadError, read_text
from backend.solver.splitter import find_course_code
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent

logger = logging.getLogger(__name__)

KINDS = {"gdb": "GDB", "assignment": "Assignment"}
RECENT_FILE_SECONDS = 60 * 60  # the same as the adapter keeps documents
MAX_WAITING_JOBS = 3
MIN_TEXT_TASK = 30


@dataclass(frozen=True)
class Source:
    message_id: str | None = None  # a document to download ...
    filename: str = ""
    text: str = ""  # ... or a task written as a message


class SolveService:
    def __init__(
        self,
        adapter: WhatsAppAdapter,
        settings: Settings,
        solver: Solver,
        qa=None,
        knowledge=None,
        clock: Callable[[], float] = time.monotonic,
        submit: Callable | None = None,
    ):
        self._adapter = adapter
        self._settings = settings
        self._solver = solver
        self._qa = qa
        self._knowledge = knowledge
        self._clock = clock
        # One job at a time: they share one token limit, and WhatsApp is never blocked.
        self._submit = submit or ThreadPoolExecutor(max_workers=1, thread_name_prefix="solve").submit
        self._latest: dict[str, tuple[float, Source]] = {}
        self._running: set[tuple[str, str]] = set()
        self._lock = threading.Lock()

    def note_document(self, event: IncomingEvent) -> None:
        if event.provider_message_id:
            source = Source(event.provider_message_id, event.media_filename or "document")
            with self._lock:
                self._latest[event.chat_id] = (self._clock(), source)

    def find_source(self, event: IncomingEvent, typed: str) -> Source | None:
        """A replied-to file or message, the captioned file, typed text, then the latest file."""
        if event.quoted_type == "document" and event.quoted_message_id:
            return Source(event.quoted_message_id, event.quoted_filename or "document")
        quoted = (event.quoted_full_text or event.quoted_text or "").strip()
        if event.quoted_message_id and event.quoted_type == "text" and quoted:
            return Source(text=quoted)
        if event.message_type == "document" and event.provider_message_id:
            return Source(event.provider_message_id, event.media_filename or "document")
        if len(typed) >= MIN_TEXT_TASK:
            return Source(text=typed)
        with self._lock:
            saved = self._latest.get(event.chat_id)
        if saved and self._clock() - saved[0] <= RECENT_FILE_SECONDS:
            return saved[1]
        return None

    def start(self, event: IncomingEvent, kind: str, typed: str) -> str | None:
        """Queue the job. Returns a refusal text, or None if it was accepted."""
        source = self.find_source(event, typed)
        if source is None:
            return ("📎 Task nahi mila. PDF/DOCX/TXT ya GDB wale message par reply kar ke "
                    f"*!solve {kind}* likhein.")
        fingerprint = source.message_id or hashlib.sha1(source.text.encode()).hexdigest()
        key = (event.chat_id, f"{kind}:{fingerprint}")
        with self._lock:
            if key in self._running:
                return "⏳ Yeh task pehle se solve ho raha hai."
            if len(self._running) >= MAX_WAITING_JOBS:
                return "🚦 Pehle se kaafi tasks line mein hain. Thori dair baad bhejein."
            self._running.add(key)
        queued = len(self._running) - 1
        self._react(event, "⏳")
        what = source.filename or "text message"
        self._say(event, f"⏳ *{KINDS[kind]}* mil gaya ({what}). Parh raha hoon"
                  + (f"; {queued} task pehle line mein hai." if queued else "."))
        self._submit(self._run, event, kind, typed, source, key)
        return None

    def _run(self, event, kind, typed, source: Source, key) -> None:
        started = self._clock()
        folder = Path(self._settings.uploads_dir).resolve() / "solutions" / uuid.uuid4().hex
        try:
            text = source.text
            if source.message_id:
                media = self._adapter.download_media(
                    event.chat_id, source.message_id, self._settings.max_pdf_mb * 1024 * 1024
                )
                text = read_text(media.data, source.filename, media.mimetype, self._settings.max_pdf_pages)
            course = find_course_code(typed, source.filename, text)
            label = KINDS[kind]
            preamble, questions = self._solver.plan(text)
            minutes = self._solver.estimate_minutes(preamble, questions)
            self._say(event, f"📝 {course or 'Course code nahi mila'}: {len(questions)} question block(s). "
                             f"Andazan {minutes}-{minutes * 2} minute lagenge.")
            solution = self._solver.solve(
                text, course=course, kind=label, retrieve=self._retriever(course)
            )
            if solution.failed == len(solution.items):
                raise LLMError(solution.items[0].error)
            blocks = documents.build_blocks(solution, label, course)
            folder.mkdir(parents=True, exist_ok=True)
            stem = f"{course or 'VU'}_{label}_Solution"
            outputs = [folder / f"{stem}.docx"]
            documents.write_docx(blocks, outputs[0])
            urdu = documents.needs_urdu(blocks)
            if not urdu:  # this PDF writer cannot join Urdu letters
                outputs.append(folder / f"{stem}.pdf")
                documents.write_pdf(blocks, outputs[1])
            sent = [self._send_file(event, path) for path in outputs]
            if not all(sent):
                raise AdapterError("one or more files could not be sent")
            took = int(self._clock() - started)
            summary = f"Time: {took // 60} min {took % 60} sec."
            if urdu:
                summary += " Urdu text ki wajah se sirf Word file bheji hai."
            warnings = sum(1 for item in solution.items if item.warning)
            if warnings:
                summary += f" {warnings} jawab word limit se lamba hai."
            if solution.failed:
                self._react(event, "❌")
                self._say(event, f"⚠️ Adhoora: {solution.failed}/{len(solution.items)} question solve nahi hue "
                                 f"(file mein NOT SOLVED likha hai). {summary}")
            else:
                self._react(event, "✅")
                self._say(event, f"✅ {label} solution tayyar. {summary} Submit karne se pehle khud check karein.")
        except ReadError as err:
            self._fail(event, str(err))
        except LLMError as err:
            logger.warning("solve: AI failed: %s", err)
            self._fail(event, "AI service se jawab nahi mila (limit ya network). Baad mein dobara try karein.")
        except AdapterError as err:
            logger.warning("solve: WhatsApp action failed: %s", err)
            self._fail(event, "File download ya send nahi ho saki. File dobara bhej kar us par reply karein.")
        except Exception:
            logger.exception("solve: unexpected error")
            self._fail(event, "Kuch masla ho gaya. Terminal ka log check karein.")
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            with self._lock:
                self._running.discard(key)

    def _retriever(self, course: str | None):
        """Handout search for this course, or None. A Drive problem never stops solving."""
        if not (course and self._qa and self._knowledge):
            return None
        try:
            docs = self._knowledge.documents(course)
            pending = self._knowledge.pending(docs)
            if pending:
                self._knowledge.index(pending)
            ids = self._knowledge.searchable_ids(docs)
        except DriveError as err:
            logger.warning("solve: handouts unavailable: %s", err)
            return None
        return (lambda question: self._qa.retrieve_from(ids, question)) if ids else None

    def _send_file(self, event: IncomingEvent, path: Path) -> bool:
        for attempt in (1, 2):
            try:
                self._adapter.send_document(event.chat_id, str(path), path.name)
                return True
            except AdapterError as err:
                logger.warning("solve: sending failed (try %d): %s", attempt, err)
        return False

    def _say(self, event: IncomingEvent, text: str) -> None:
        try:
            self._adapter.send_text(event.chat_id, text)
        except AdapterError as err:
            logger.warning("solve: could not send a message: %s", err)

    def _react(self, event: IncomingEvent, emoji: str) -> None:
        if not event.provider_message_id:
            return
        try:
            self._adapter.react(event.chat_id, event.provider_message_id, emoji, event.raw_participant)
        except AdapterError as err:
            logger.warning("solve: could not react: %s", err)

    def _fail(self, event: IncomingEvent, text: str) -> None:
        self._react(event, "❌")
        self._say(event, f"❌ {text}")