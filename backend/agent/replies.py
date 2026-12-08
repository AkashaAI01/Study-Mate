"""Professional, consistent WhatsApp messages sent by AK.

Identity: AK is the assistant. Its owner is Ak Owner — Akasha.
WhatsApp formatting: *bold*, _italic_.
"""

ONLY_ADMINS = "🔒 Only group admins can use this command."
ONLY_OWNER = "🔒 Only my owner can use this command."
NEED_ADMIN = "⚠️ I need to be a group admin to do that. Please make me an admin."
SLOW_DOWN = "⏳ Please wait a moment before trying again."
MISTAKES_NOTE = (
    "⚠️ I can make mistakes. Please confirm important facts with your teacher."
)


def with_signature(text: str) -> str:
    """Add AK's signature once to a user-facing message."""
    text = text.rstrip()
    return text if text.endswith("— Akasha") else f"{text}\n\n— Akasha"


def intro(name: str) -> str:
    return (
        f"🤖 *{name} — AI Assistant*\n"
        "*Owner:* Ak Owner — Akasha\n"
        "I'm an AI assistant built and managed by Akasha. I help with approved study "
        "materials, academic questions and group support while following the group's rules."
    )


def greeting(name: str) -> str:
    return (
        f"👋 Hello! I'm *{name}*, your AI assistant.\n"
        "I'm here to help with approved study materials, academic questions and group support.\n"
        "Type *!help* to see what I can do."
    )


def help_text(name: str) -> str:
    low = name.lower()
    return (
        f"{intro(name)}\n\n"
        "📚 *Everyone*\n"
        "• *!help* — show this menu\n"
        "• *!status* — see this group's settings\n"
        "• *!notes <book code>* — pick Handouts, Midterm or Final Term files (e.g. !notes CS101)\n"
        "• *!handouts <book code>* — handouts\n"
        "• *!midterm files <book code>* — midterm files\n"
        "• *!finalterm files <book code>* — final term files\n"
        "• *!assignments <book code>* — assignments\n"
        "• *!ask <book code> <question>* — ask from the library notes (e.g. !ask CS301 what is a pointer?)\n\n"
        "🛡️ *Group admins*\n"
        "• *!sticker on / off* — delete stickers and GIFs, warn the sender, and remove them after 5 warnings\n"
        "• *!groupstatus on / off* — the same for group status posts\n"
        "• *!kick @member* — remove a member (mention them or reply to their message)\n"
        "• *!add 923001234567* — add a member by phone number, with the country code\n"
        "• *!close / !open* — only admins can write / everyone can write\n"
        "• *!resetwarn @member* — clear a member's warnings\n"
        "• *!grouptimer on / off / status / close 23:00 / open 07:00* — close and open the group daily\n"
        "• *!tagall <text>* — send an IMPORTANT announcement that notifies everyone\n\n"
        "👑 *Owner only*\n"
        f"• *!{low} on / off* — switch me on or off in this group\n"
        "• *!ask on / off* — switch question answering on or off\n"
        "• *!chat on / off* — switch AI Chat on or off (owner and admins can chat with me)\n\n"
        f"{MISTAKES_NOTE}"
    )


def bot_on(name: str) -> str:
    return (
        f"🟢 *{name} is now ON.*\n"
        "I'm ready to assist this group whenever WhatsApp, the internet and my hosting "
        "service are connected and operational. Type *!help* to explore my features."
    )


def bot_off(name: str) -> str:
    return (
        f"🔴 *{name} is now OFF* in this group.\n"
        "I’ll stay quiet here until my owner, Ak Owner — Akasha, turns me on again."
    )


def already(name: str, on: bool) -> str:
    state = "ON" if on else "OFF"
    return f"ℹ️ *{name} is already {state}* in this group. No changes were made."


def status(
    name: str,
    ask_on: bool,
    sticker_on: bool,
    gstatus_on: bool,
    bot_admin: bool,
    chat_on: bool = False,
) -> str:
    def rule(flag: bool) -> str:
        return "🛡️ ON (deleted and warned)" if flag else "✅ OFF (allowed)"

    return (
        f"📊 *{name} status*\n"
        f"• {name}: ✅ ON\n"
        f"• Questions (!ask): {'✅ ON' if ask_on else '⏸️ OFF'}\n"
        f"• AI Chat: {'✅ ON' if chat_on else '⏸️ OFF'}\n"
        f"• Stickers and GIFs: {rule(sticker_on)}\n"
        f"• Group status posts: {rule(gstatus_on)}\n"
        f"• I am a group admin: {'✅ yes' if bot_admin else '❌ no (I need it to delete or remove)'}"
    )


def rule_on(label: str, noun: str, bot_admin: bool) -> str:
    text = f"🛡️ *{label} is now ON.*\n{noun} from non-admin members will be removed and the sender warned."
    if not bot_admin:
        text += "\n⚠️ I'm not a group admin yet, so I can't delete anything. Please make me an admin."
    return text


def rule_off(label: str, noun: str) -> str:
    return f"✅ *{label} is now OFF.*\n{noun} are allowed."


def rule_usage(command: str) -> str:
    return f"💡 Use *!{command} on* or *!{command} off*."


def rule_already(label: str, on: bool) -> str:
    state = "ON" if on else "OFF"
    return f"ℹ️ *{label} is already {state}.* No changes were made."


def ask_already(on: bool) -> str:
    state = "ON" if on else "OFF"
    return f"ℹ️ *Academic Q&A is already {state}.* No changes were made."


def timer_already(on: bool) -> str:
    state = "ON" if on else "OFF"
    return f"ℹ️ *The group timer is already {state}.* No changes were made."


def warning(who: str, noun: str, count: int, limit: int) -> str:
    return f"⚠️ @{who} {noun} are not allowed in this group. Warning {count}/{limit}."


def warning_limit(who: str, limit: int) -> str:
    return f"🚨 @{who} has reached {limit} warnings. Admins, you can decide what to do next."


def warnings_cleared(who: str) -> str:
    return f"♻️ Warnings cleared for @{who}."


def need_target(command: str) -> str:
    return f"💡 Mention the member or reply to their message, then write *!{command}*."


def removed(who: str) -> str:
    return f"✅ Removed @{who} from the group."


def added() -> str:
    return "✅ Added the new member to the group."


def add_usage() -> str:
    return "💡 Write the number with the country code, for example: *!add 923001234567*"


def group_closed() -> str:
    return "🔒 *The group is now closed.* Only admins can send messages."


def group_opened() -> str:
    return "🔓 *The group is now open.* All members can send messages."


def group_already(closed: bool) -> str:
    state = "closed" if closed else "open"
    return f"ℹ️ The group is already *{state}*. No settings were changed."


# --- questions and answers -------------------------------------------------
def ask_off() -> str:
    return "⏸️ Question answering is turned off in this group."


def ask_on() -> str:
    return "📚 *Academic Q&A is now ON.*\nUse *!ask <book code> <question>*. I answer from the approved study library and include source details."


def ask_switched_off() -> str:
    return "⏸️ *Questions are now OFF* in this group."


def ask_usage() -> str:
    return "💡 Write your question after the command, for example:\n*!ask What is photosynthesis?*"


def ask_too_long(limit: int) -> str:
    return f"✂️ Please keep your question under {limit} characters."


def answer(text: str, sources: list[tuple[int, str, int]]) -> str:
    lines = [f"🤖 {text.strip()}", "", "📚 *Sources*"]
    lines += [f"[{number}] {title} — page {page}" for number, title, page in sources]
    lines += ["", MISTAKES_NOTE]
    return "\n".join(lines)


def not_found() -> str:
    return (
        "🔎 I couldn't find this in this group's approved notes, so I won't guess.\n"
        "Try rephrasing your question, or ask your teacher. 📘"
    )


def trouble() -> str:
    return "⚠️ I'm having trouble right now. Please try again in a moment. 🙏"


# --- study materials -----------------------------------------------------------
NOTES_MENU_LINES = ("1. Handouts", "2. Midterm Files", "3. Final Term Files")


def notes_menu(book_code: str, minutes: int) -> str:
    return (
        f"📚 *Study Material Menu* — {book_code}\n\n"
        + "\n".join(NOTES_MENU_LINES)
        + f"\n\nReply with *1*, *2* or *3* within {minutes} minutes."
    )


def notes_usage() -> str:
    return "💡 Write the book code after the command, for example:\n*!notes CS101*"


def material_usage(command: str) -> str:
    examples = {
        "handouts": "!handouts CS101",
        "midterm": "!midterm files CS101",
        "finalterm": "!finalterm files CS101",
        "assignments": "!assignments CS101",
    }
    return f"💡 Write the book code like this:\n*{examples[command]}*"


def invalid_book_code() -> str:
    return (
        "⚠️ That doesn't look like a book code. "
        "Use letters and numbers only, for example *CS101*."
    )


def materials_missing(label: str, book_code: str) -> str:
    return (
        f"🔎 I couldn't find any *{label}* for *{book_code}* in the library.\n"
        "Please check the book code (for example *CS101*)."
    )


def drive_not_connected() -> str:
    return (
        "📚 The study library isn't connected yet. "
        "Please ask my owner to finish the Google Drive setup."
    )


def drive_unavailable() -> str:
    return "⚠️ I couldn't reach the study library right now. Please try again in a moment."


def materials_more(hidden: int) -> str:
    return f"… and {hidden} more file{'s' if hidden != 1 else ''}. Ask an admin if you need them."


def library_sending(title: str = "") -> str:
    """Generic caption: never disclose the original Google Drive filename."""
    return "📚 *Fetched from AK's Library*\n🎓 Your study material is ready!\n— Akasha"


def library_failed() -> str:
    return "⚠️ I couldn't send that file right now. Please try again in a moment."


# --- AK AI Chat ---------------------------------------------------------------------
def chat_on() -> str:
    return (
        "💬 *AK AI Chat is now ON.*\n"
        "The owner and group admins can now chat with me naturally. "
        "Other members can continue using the commands available to them."
    )


def chat_off() -> str:
    return "⏸️ *AI Chat is now OFF* in this group."


def chat_already(on: bool) -> str:
    return f"ℹ️ AI Chat is already {'ON' if on else 'OFF'} in this group."


def chat_usage() -> str:
    return "💡 Use *!chat on* or *!chat off*."


def chat_too_long(limit: int) -> str:
    return f"✂️ Please keep your message under {limit} characters."


# --- !ask from Google Drive ---------------------------------------------------------
def ask_needs_book_code() -> str:
    return (
        "💡 Write the book code first, then your question, for example:\n"
        "*!ask CS301 what is a pointer?*"
    )


def ask_no_book(book_code: str) -> str:
    return (
        f"🔎 I couldn't find any notes for *{book_code}* in the library "
        "(handouts, midterm or final term files). Please check the book code."
    )


def ask_reading(book_code: str, count: int) -> str:
    return (
        f"⏳ Reading {count} file{'s' if count != 1 else ''} for *{book_code}* "
        "for the first time. This can take a minute…"
    )


def ask_unreadable(book_code: str) -> str:
    return (
        f"📄 I found files for *{book_code}* but couldn't read any text in them "
        f"(they may be scanned images). You can still get the files with "
        f"*!handouts {book_code}*."
    )


def ask_still_reading(count: int) -> str:
    return (
        f"ℹ️ I'm still reading {count} more file{'s' if count != 1 else ''} for this "
        "book. Ask again in a few minutes for a fuller answer."
    )


# --- sticker auto-kick -----------------------------------------------------------------
def autokick_done(who: str, limit: int) -> str:
    return (
        f"🚨 @{who} has been removed from the group after {limit} warnings "
        "for sending stickers or GIFs. Please follow the group rules."
    )


def autokick_failed(who: str, limit: int, admins: list[str]) -> str:
    tags = " ".join(f"@{a}" for a in admins)
    return (
        f"⚠️ @{who} reached {limit} warnings for stickers or GIFs, but I could not "
        f"remove them. {tags}\nPlease remove them by hand. "
        "(I need to be a group admin, and WhatsApp must allow it.)"
    )


# --- daily group timer ----------------------------------------------------------------
def timer_usage() -> str:
    return (
        "⏰ *Group timer*\n"
        "• *!grouptimer on* / *off*\n"
        "• *!grouptimer status*\n"
        "• *!grouptimer close 23:00* — daily closing time\n"
        "• *!grouptimer open 07:00* — daily opening time\n"
        "Times are 24-hour, Pakistan time."
    )


def timer_same_time() -> str:
    return "⚠️ The closing and opening times must be different."


def timer_on(close: str, open_: str, bot_admin: bool) -> str:
    text = (
        f"⏰ *Group timer is now ON.*\nThe group closes daily at *{close}* and opens at "
        f"*{open_}* (Pakistan time). The schedule takes effect at the next scheduled time."
    )
    if not bot_admin:
        text += "\n⚠️ I'm not a group admin yet, so I can't open or close the group. Please make me an admin."
    return text


def timer_off() -> str:
    return "⏸️ *Group timer is OFF.* The group will no longer open or close by itself."


def timer_time_set(kind: str, value: str, enabled: bool) -> str:
    word = "closes" if kind == "close" else "opens"
    text = f"✅ The group now {word} every day at *{value}* (Pakistan time)."
    if not enabled:
        text += "\nThe timer is OFF. Use *!grouptimer on* to start it."
    return text


def timer_status(
    enabled: bool, close: str, open_: str, now_text: str, bot_admin: bool
) -> str:
    return (
        "⏰ *Group timer*\n"
        f"• Timer: {'✅ ON' if enabled else '⏸️ OFF'}\n"
        f"• Closes daily at: *{close}*\n"
        f"• Opens daily at: *{open_}*\n"
        f"• Time zone: Asia/Karachi (now {now_text})\n"
        f"• I am a group admin: {'yes' if bot_admin else 'no (needed to open/close)'}"
    )


def timer_closed_notice() -> str:
    return "🔒 It's closing time. The group is now closed (only admins can write). It will open again in the morning."


def timer_opened_notice() -> str:
    return "🔓 Good morning! The group is now open. Everyone can send messages."


def timer_failed(admins: list[str], closing: bool) -> str:
    tags = " ".join(f"@{a}" for a in admins)
    action = "close" if closing else "open"
    return (
        f"⚠️ {tags}\nI could not {action} the group automatically. "
        f"Please {action} it by hand, and check that I am a group admin."
    ).strip()


# --- !tagall ----------------------------------------------------------------------------
def tagall_usage() -> str:
    return "💡 Write your announcement after the command, for example:\n*!tagall Class starts at 9 tomorrow*"


def tagall_too_long(limit: int) -> str:
    return f"✂️ Please keep the announcement under {limit} characters."


def tagall_wait() -> str:
    return "⏳ An announcement was just sent. Please wait a minute before sending another."


def tagall_failed() -> str:
    return "⚠️ I could not send the announcement. Please try again in a moment."


def announcement(text: str) -> str:
    """Only the bold heading and the admin's own text are visible."""
    return f"*IMPORTANT Announcement*\n\n{text}"