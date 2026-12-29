"""!solve gdb / !solve assignment: find the task, solve it in the background, send the files."""

import hashlib
import logging
import shutil
import threading
import time
import uuid
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from backend.agent.llm import LLMError
from backend.config import Settings
from backend.materials.drive import DriveError
from backend.solver import documents
from backend.solver.analysis import make_plan, student_fields
from backend.solver.checks import blank_identity, check_file
from backend.solver.engine import Solver
from backend.solver.intake import Bundle, load
from backend.solver.reader import CODE_EXTENSIONS, ReadError
from backend.solver.splitter import find_course_code
from backend.whatsapp.adapter import AdapterError, WhatsAppAdapter
from backend.whatsapp.events import IncomingEvent

logger = logging.getLogger(__name__)

KINDS = {"gdb": "GDB", "assignment": "Assignment"}
RECENT_FILE_SECONDS = 60 * 60  # the same as the adapter keeps documents
MAX_WAITING_JOBS = 3
MIN_TEXT_TASK = 30
MAX_MESSAGE_CHARS = 3800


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
            return ("📎 Task nahi mila. PDF/DOC/DOCX/TXT/ZIP/RAR ya GDB wale message par reply kar ke "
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
            bundle = self._load(event, typed, source)
            self._solve_and_send(event, KINDS[kind], typed, source, bundle, folder, started)
        except ReadError as err:
            self._fail(event, str(err))
        except LLMError as err:
            logger.warning("solve: AI failed: %s", err)
            self._fail(event, f"Solve nahi ho saka. Wajah: {err}")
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

    def _load(self, event, typed: str, source: Source) -> Bundle:
        if not source.message_id:
            return Bundle("", source.text)
        media = self._adapter.download_media(
            event.chat_id, source.message_id, self._settings.max_pdf_mb * 1024 * 1024
        )
        return load(media.data, source.filename, media.mimetype, typed, self._settings.max_pdf_pages)

    def _solve_and_send(self, event, label, typed, source, bundle, folder, started) -> None:
        text = bundle.main_text
        course = find_course_code(typed, source.filename, bundle.main_name, text)
        preamble, questions = self._solver.plan(text)
        minutes = 2 * self._solver.estimate_minutes(preamble, questions) + 1  # solve + review
        found = f" Archive mein question file: {bundle.main_name}; {len(bundle.supporting)} supporting file(s)." \
            if bundle.supporting or bundle.unread else ""
        self._say(event, f"📝 {course or 'Course code nahi mila'}: {len(questions)} question block(s).{found} "
                         f"Andazan {minutes}-{minutes * 2} minute lagenge.")

        stem = f"{course or 'VU'}_{label}_Solution"
        plan = make_plan(text, self._solver.analyze(text), label, stem)
        problems = list(plan.problems) + [f"Task mein maloomat kam: {m}" for m in plan.missing]
        if bundle.unread:
            problems.append("Yeh files parhi nahi gayin: " + ", ".join(bundle.unread[:5]))
        rules = plan.instructions
        context = bundle.context()
        documents_wanted = [o for o in plan.outputs if o.ext not in CODE_EXTENSIONS]
        code_wanted = [o for o in plan.outputs if o.ext in CODE_EXTENSIONS]
        folder.mkdir(parents=True, exist_ok=True)
        outputs: list[Path] = []
        message = ""

        if documents_wanted:
            solution = self._solver.solve(
                text, course=course, kind=label, retrieve=self._retriever(course),
                rules=rules, context=context,
            )
            if solution.failed == len(solution.items):
                raise LLMError(solution.items[0].error)
            if len(solution.items) != len(questions):
                problems.append("kuch sawal reh gaye")
            problems += [f"Q{n}: solve nahi hua" for n, item in enumerate(solution.items, 1) if item.error]
            problems += solution.problems
            blocks = documents.build_blocks(solution, label, course, student_fields(text))
            for wanted in documents_wanted:
                path = folder / wanted.filename
                if wanted.ext == "message":
                    # The answer only, ready to paste into the GDB box.
                    message = "\n\n".join(blank_identity(i.answer or "NOT SOLVED") for i in solution.items)
                    if len(message) <= MAX_MESSAGE_CHARS:
                        continue
                    message, path = "", folder / f"{stem}.docx"
                if path.suffix == ".docx":
                    documents.write_docx(blocks, path)
                elif path.suffix == ".txt":
                    documents.write_txt(blocks, path)
                elif documents.needs_urdu(blocks):
                    problems.append("Urdu text ki PDF sahi nahi ban sakti; Word se PDF banayein.")
                    path = folder / f"{stem}.docx"
                    documents.write_docx(blocks, path)
                else:
                    documents.write_pdf(blocks, path)
                if path not in outputs:
                    outputs.append(path)

        if code_wanted:
            task = self._solver.fit(text, self._solver.part_chars * 2 // 3)
            if context:
                task += "\n\nSupporting files:\n" + self._solver.fit(context, self._solver.part_chars // 3)
            for wanted in code_wanted:
                which = f"\n\nThis file holds: {wanted.questions}" if wanted.questions else ""
                others = ", ".join(o.filename for o in code_wanted if o is not wanted)
                which += f"\nOther files written separately: {others}" if others else ""
                code, wrong = self._solver.write_code(task + which, wanted.filename, plan.language, rules)
                path = folder / wanted.filename
                path.write_text(blank_identity(code, code=True), encoding="utf-8", newline="\n")
                outputs.append(path)
                problems += [f"{wanted.filename}: {w}" for w in wrong]

        for path in outputs:
            problems += check_file(path)
        if plan.zip_name and outputs:
            archive_path = folder / plan.zip_name
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in outputs:
                    archive.write(path, path.name)
            outputs = [archive_path]

        if message:
            self._adapter.send_text(event.chat_id, message)
        if not all([self._send_file(event, path) for path in outputs]):
            raise AdapterError("one or more files could not be sent")
        took = int(self._clock() - started)
        self._report(event, label, problems, took)

    def _report(self, event, label: str, problems: list[str], took: int) -> None:
        if problems:
            self._react(event, "❌")
            listed = "\n".join(f"• {p}" for p in problems[:10])
            more = f"\n• aur {len(problems) - 10} masle" if len(problems) > 10 else ""
            head = f"⚠️ {label} solution *mukammal verify nahi hua*:\n{listed}{more}"
        else:
            self._react(event, "✅")
            head = f"✅ {label} solution generated successfully!"
        self._say(event, f"{head}\n\nSubmit karne se pehle khud review karein:\n"
                         "1. Apna Student Name, ID aur baqi details khud likhein.\n"
                         "2. Har jawab aur calculation check karein.\n"
                         "3. Code khud chala kar dekhein (maine chalaya nahi).\n"
                         "4. Teacher ki tamam instructions aur file format check karein.\n"
                         "5. Zaroori tabdeeliyan kar ke apne alfaaz mein submit karein.\n\n"
                         f"Koi student identity insert nahi ki gayi. Time: {took // 60} min {took % 60} sec.")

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