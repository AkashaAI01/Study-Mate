"""Personalized messages: birthday wishes, friendly roasts, congratulations, ...

An authorized speaker (the Master Owner or a group admin) tags a member, or replies to
a member's message, and asks AK for a message about them. This module only PLANS the
task; whether the speaker may ask was already decided by core/identity.py.

Owner protection lives here, in code, BEFORE the AI model is called: a roast or insult
aimed at the Master Owner (tagged, replied to, or named) is refused outright.
"""

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from backend.config import Settings
from backend.core.identity import is_owner_identity, owner_aliases
from backend.core.permissions import AdminChecker
from backend.services.conversation_memory import ConversationMemory
from backend.whatsapp.events import IncomingEvent, jid_user

MAX_TARGETS = 3

# English, Roman Urdu and Urdu words. Checked in this order.
INTENT_WORDS = {
    "roast": (
        "roast",
        "mazak",
        "mazaq",
        "mazaaq",
        "udao",
        "udana",
        "khinchai",
        "روسٹ",
        "مذاق",
    ),
    "birthday": (
        "birthday",
        "bday",
        "b'day",
        "janamdin",
        "salgirah",
        "سالگرہ",
        "برتھ ڈے",
    ),
    "congratulations": ("congrat", "mubarak", "mubarik", "مبارک"),
    "appreciation": ("appreciat", "tareef", "shabash", "well done", "تعریف", "شاباش"),
    "motivation": ("motivat", "hosla", "hausla", "himmat", "encourage", "حوصلہ"),
    "funny": ("funny", "mazahiya", "hasao", "hansao", "مزاحیہ"),
}
INSULT_WORDS = (
    "insult", "beizzati", "bezati", "gali", "zaleel", "humiliate", "mock", "tauheen",
    "burai", "bura bhala", "بے عزتی", "گالی", "توہین",
)  # fmt: skip

# Words that make a sentence an ORDER to AK ("isko birthday wish karo"), as opposed to a
# greeting between people ("@Ali happy birthday!").
INSTRUCTION_WORDS = (
    "karo", "kar do", "kardo", "kro", "krdo", "kariye", "kijiye", "likho", "likh do", "bolo",
    "bol do", "bhejo", "bhej do", "de do", "dedo", "udao", "udana", "batao",
    "please", "write", "say", "send", "make", "give", "tell",
)  # fmt: skip

GUIDANCE = {
    "roast": "A friendly, light-hearted roast: funny, never cruel.",
    "birthday": "A warm, cheerful birthday wish with a kind dua.",
    "congratulations": "A sincere, cheerful congratulation.",
    "appreciation": "A heartfelt appreciation message.",
    "motivation": "An encouraging, motivating message.",
    "funny": "A funny, good-natured message.",
}


@dataclass(frozen=True)
class Target:
    id: str  # the member's ID exactly as WhatsApp gave it (used to tag them)
    key: str
    name: str | None
    is_owner: bool


@dataclass(frozen=True)
class PersonalPlan:
    kind: str
    targets: list[Target]
    refuse: bool = False  # True: the request is aimed at the Master Owner


def detect_intent(text: str) -> str | None:
    lowered = text.lower()
    for kind, words in INTENT_WORDS.items():
        if any(word in lowered for word in words):
            return kind
    return None


def _wants_insult(text: str, intent: str | None) -> bool:
    lowered = text.lower()
    return intent == "roast" or any(word in lowered for word in INSULT_WORDS)


def _names_owner(text: str, aliases: list[str]) -> bool:
    lowered = text.lower()
    return any(
        re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", lowered) for alias in aliases
    )


def is_personal_instruction(event: IncomingEvent, text: str, bot_users: set[str]) -> bool:
    """An order for a personal message, aimed at a tagged (or replied-to) member, without
    saying "AK": for example "@Ahmed isko birthday wish karo". Only used for speakers who
    are already authorized; ordinary greetings between people do not count."""
    lowered = text.lower()
    has_target = any(jid_user(m) not in bot_users for m in event.mentioned_ids) or (
        bool(event.quoted_sender_id) and jid_user(event.quoted_sender_id) not in bot_users
    )
    return (
        has_target
        and detect_intent(text) is not None
        and any(word in lowered for word in INSTRUCTION_WORDS)
    )


def owner_insult_requested(settings: Settings, text: str) -> bool:
    """True if the text asks for an insult or roast and names the Master Owner."""
    return _wants_insult(text, detect_intent(text)) and _names_owner(
        text, owner_aliases(settings)
    )


def plan_personal(
    settings: Settings,
    admins: AdminChecker,
    memory: ConversationMemory,
    session: Session,
    event: IncomingEvent,
    text: str,
    bot_users: set[str],
) -> PersonalPlan | None:
    """None means: not a personalized request, just talk normally."""
    intent = detect_intent(text)

    tagged = [m for m in event.mentioned_ids if jid_user(m) not in bot_users]
    candidates = tagged or (
        [event.quoted_sender_id]
        if event.quoted_sender_id and jid_user(event.quoted_sender_id) not in bot_users
        else []
    )  # tagged people win over the author of the replied-to message
    ids: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if jid_user(candidate) not in seen:
            seen.add(jid_user(candidate))
            ids.append(candidate)
    targets = []
    for i in ids[:MAX_TARGETS]:
        key = admins.member_key(event.chat_id, [i])
        owner = is_owner_identity(settings, admins, event.chat_id, [i])
        # The owner is always called by the respectful name from the settings.
        name = settings.owner_call_name if owner else memory.name_of(session, event.chat_id, key)
        targets.append(Target(id=i, key=key, name=name, is_owner=owner))

    owner_hit = any(t.is_owner for t in targets) or _names_owner(
        text, owner_aliases(settings)
    )
    if _wants_insult(text, intent) and owner_hit:
        return PersonalPlan(intent or "roast", targets, refuse=True)
    if intent and targets:
        return PersonalPlan(intent, targets)
    return None


def task_note(plan: PersonalPlan) -> str:
    named = [t.name for t in plan.targets if t.name]
    unnamed = [t for t in plan.targets if not t.name]
    lines = [
        f"PERSONAL MESSAGE TASK ({plan.kind}): the speaker wants ONE short message "
        f"(at most 60 words) posted in the group about {len(plan.targets)} member(s). "
        + GUIDANCE[plan.kind]
        + " Never use abusive language, slurs, or attacks on religion, caste, ethnicity, "
        "body, health, family or private information."
    ]
    if named:
        lines.append("Use their names in the message: " + ", ".join(named) + ".")
    if unnamed:
        lines.append(
            "For a member whose name is unknown, write the exact placeholder {TARGET} "
            "where you would write their name."
        )
    return "\n".join(lines)


def finalize(plan: PersonalPlan, text: str) -> tuple[str, list[str]]:
    """Fill in the placeholder with real @tags (WhatsApp shows each person's own name).
    Returns the final text and the IDs to mention."""
    unnamed = [t for t in plan.targets if not t.name]
    tags = " ".join(f"@{jid_user(t.id)}" for t in unnamed)
    if "{TARGET}" in text:
        text = text.replace("{TARGET}", tags or "")
    elif tags:
        text = f"{tags} {text}"
    return text.strip(), [t.id for t in unnamed]