"""Every message AK sends to people, in one place so the wording is easy to edit.

WhatsApp formatting: *bold*, _italic_. Keep the emoji few and meaningful.
"""

ONLY_ADMINS = "🔒 Only group admins can use this command."
ONLY_OWNER = "🔒 Only my owner can use this command."
NEED_ADMIN = "⚠️ I need to be a group admin to do that. Please make me an admin."
SLOW_DOWN = "⏳ Please wait a moment before trying again."
MISTAKES_NOTE = (
    "⚠️ I can make mistakes. Please confirm important facts with your teacher."
)


def intro(name: str) -> str:
    return (
        f"🤖 *{name} — Study Mate Assistant*\n"
        f"I'm an AI assistant created by Abu Akasha. I help with study notes, files and "
        "assignments, and I keep this group disciplined."
    )


def greeting(name: str) -> str:
    return f"👋 Hi, I'm {name}, an AI assistant created by Abu Akasha. Type *!help* to see what I can do."


def help_text(name: str) -> str:
    low = name.lower()
    return (
        f"{intro(name)}\n\n"
        "📚 *Everyone*\n"
        "• *!help* — show this menu\n"
        "• *!status* — see this group's settings\n"
        "• *!notes* — browse study notes\n"
        "• *!assignment* — browse assignments\n"
        "• *!papers* — browse past papers\n"
        "• *!ask <question>* — ask a question from this group's notes\n\n"
        "🛡️ *Group admins*\n"
        "• *!sticker on / off* — delete stickers and GIFs and warn the sender, or allow them\n"
        "• *!groupstatus on / off* — the same for group status posts\n"
        "• *!kick @member* — remove a member (mention them or reply to their message)\n"
        "• *!add 923001234567* — add a member by phone number, with the country code\n"
        "• *!close / !open* — only admins can write / everyone can write\n"
        "• *!resetwarn @member* — clear a member's warnings\n\n"
        "👑 *Owner only*\n"
        f"• *!{low} on / off* — switch me on or off in this group\n"
        "• *!ask on / off* — switch question answering on or off\n\n"
        f"{MISTAKES_NOTE}"
    )


def bot_on(name: str) -> str:
    return f"✅ *{name} is now ON* in this group.\nType *!help* to see what I can do."


def bot_off(name: str) -> str:
    return (
        f"⏸️ *{name} is now OFF* in this group.\nOnly my owner can switch me on again."
    )


def already(name: str, on: bool) -> str:
    return f"ℹ️ {name} is already {'ON' if on else 'OFF'} in this group."


def status(
    name: str, ask_on: bool, sticker_on: bool, gstatus_on: bool, bot_admin: bool
) -> str:
    def rule(flag: bool) -> str:
        return "🛡️ ON (deleted and warned)" if flag else "✅ OFF (allowed)"

    return (
        f"📊 *{name} status*\n"
        f"• {name}: ✅ ON\n"
        f"• Questions (!ask): {'✅ ON' if ask_on else '⏸️ OFF'}\n"
        f"• Stickers and GIFs: {rule(sticker_on)}\n"
        f"• Group status posts: {rule(gstatus_on)}\n"
        f"• I am a group admin: {'✅ yes' if bot_admin else '❌ no (I need it to delete or remove)'}"
    )


def rule_on(label: str, noun: str, bot_admin: bool) -> str:
    text = f"🛡️ *{label} is now ON.*\n{noun} from members will be deleted and the sender warned."
    if not bot_admin:
        text += "\n⚠️ I'm not a group admin yet, so I can't delete anything. Please make me an admin."
    return text


def rule_off(label: str, noun: str) -> str:
    return f"✅ *{label} is now OFF.*\n{noun} are allowed."


def rule_usage(command: str) -> str:
    return f"💡 Use *!{command} on* or *!{command} off*."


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
    return "🔒 The group is now closed. Only admins can send messages."


def group_opened() -> str:
    return "🔓 The group is now open. Everyone can send messages."


# --- questions and answers -------------------------------------------------
def ask_off() -> str:
    return "⏸️ Question answering is turned off in this group."


def ask_on() -> str:
    return "✅ *Questions are now ON.*\nAsk with *!ask <question>*. I answer only from this group's approved notes, and I show where the answer came from. 📚"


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


# --- library -----------------------------------------------------------------
LIBRARY_LABELS = {
    "notes": ("📚", "Study notes", "No notes have been added to this group yet."),
    "assignment": (
        "📝",
        "Assignments",
        "No assignments have been added to this group yet.",
    ),
    "papers": (
        "📄",
        "Past papers",
        "No past papers have been added to this group yet.",
    ),
}


def library_empty(command: str) -> str:
    icon, _, empty = LIBRARY_LABELS[command]
    return f"{icon} {empty}"


def library_list(
    command: str, items: list[tuple[str, str, int]], hidden: int = 0
) -> str:
    icon, label, _ = LIBRARY_LABELS[command]
    lines = [f"{icon} *{label}* ({len(items) + hidden})", ""]
    for number, (title, subject, pages) in enumerate(items, start=1):
        extra = f" · {subject}" if subject else ""
        lines.append(f"{number}. {title}{extra} · {pages} pages")
    if hidden:
        lines.append(f"… and {hidden} more. Search with *!{command} <words>*.")
    example = 1 if len(items) + hidden == 1 else 2
    lines += [
        "",
        f"Send *!{command} {example}* to get file number {example}, or *!{command} <words>* to search.",
    ]
    return "\n".join(lines)


def library_no_match(command: str) -> str:
    return f"🔎 I couldn't find a match. Send *!{command}* to see the full list."


def library_sending(title: str) -> str:
    return f"📤 Sending *{title}*…"


def library_failed() -> str:
    return "⚠️ I couldn't send that file right now. Please try again in a moment."