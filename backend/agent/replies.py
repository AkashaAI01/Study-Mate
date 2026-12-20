"""Every message AK sends to people, in one place so the wording is easy to edit.

WhatsApp formatting: *bold* for headings and key facts, _italic_ for gentle side notes.
Keep the emoji few and meaningful.

Signature: messages that speak as AK end with ``SIGNATURE`` ("— Akasha"). Always add it with
``_sign()``, which never adds it twice. Short denials, usage hints and per-event moderation
warnings are left unsigned on purpose so busy groups are not flooded with footers.
"""

from datetime import datetime, timedelta, timezone

SIGNATURE = "— Akasha"

# Pakistan is UTC+5 all year (no daylight saving), so a fixed offset needs no tz database.
_PAKISTAN = timezone(timedelta(hours=5))

NIGHT_REMINDERS = [
    (
        "📖 *Quranic Ayat — Surah Ar-Ra'd (13:28)*\n"
        "الَّذِينَ آمَنُوا وَتَطْمَئِنُّ قُلُوبُهُم بِذِكْرِ اللَّهِ ۗ\n"
        "_Allazeena aamanoo wa tatma'innu quloobuhum bizikrillah._\n"
        "🤍 Translation: Surely, in the remembrance of Allah "
        "do hearts find comfort."
    ),
    (
        "📖 *Quranic Ayat — Surah Ash-Sharh (94:5–6)*\n"
        "فَإِنَّ مَعَ الْعُسْرِ يُسْرًا ۝ إِنَّ مَعَ الْعُسْرِ يُسْرًا\n"
        "_Fa inna ma'al usri yusra. Inna ma'al usri yusra._\n"
        "🤍 Translation: Indeed, with hardship comes ease."
    ),
    (
        "📖 *Quranic Ayat — Surah Al-Baqarah (2:286)*\n"
        "لَا يُكَلِّفُ اللَّهُ نَفْسًا إِلَّا وُسْعَهَا\n"
        "_La yukallifullahu nafsan illa wus'aha._\n"
        "🤍 Translation: Allah does not burden a soul "
        "beyond what it can bear."
    ),
    (
        "📖 *Quranic Ayat — Surah Al-Baqarah (2:152)*\n"
        "فَاذْكُرُونِي أَذْكُرْكُمْ وَاشْكُرُوا لِي وَلَا تَكْفُرُونِ\n"
        "_Fazkurooni azkurkum washkuroo lee wa la takfuroon._\n"
        "🤍 Translation: Remember Me; I will remember you. "
        "Be grateful to Me and do not deny Me."
    ),
    (
        "📖 *Quranic Ayat — Surah Az-Zumar (39:53)*\n"
        "لَا تَقْنَطُوا مِن رَّحْمَةِ اللَّهِ\n"
        "_La taqnatoo mir rahmatillah._\n"
        "🤍 Translation: Do not despair of the mercy of Allah."
    ),
    (
        "📖 *Quranic Ayat — Surah Al-Baqarah (2:255)*\n"
        "اللَّهُ لَا إِلَٰهَ إِلَّا هُوَ الْحَيُّ الْقَيُّومُ\n"
        "_Allahu la ilaha illa huwal hayyul qayyoom._\n"
        "🤍 Translation: Allah — there is no deity except Him, "
        "the Ever-Living, the Sustainer of all."
    ),
    (
        "🤲 *Masnoon Night Dua*\n"
        "بِاسْمِكَ اللَّهُمَّ أَمُوتُ وَأَحْيَا\n"
        "_Bismika Allahumma amootu wa ahya._\n"
        "🤍 Translation: In Your name, O Allah, I die and I live.\n"
        "📚 Reference: Sahih al-Bukhari 6324"
    ),
    (
        "🤲 *Masnoon Dua — Before Sleeping*\n"
        "اللَّهُمَّ قِنِي عَذَابَكَ يَوْمَ تَبْعَثُ عِبَادَكَ\n"
        "_Allahumma qini 'adhabaka yawma tab'athu 'ibadak._\n"
        "🤍 Translation: O Allah, protect me from Your punishment "
        "on the Day You resurrect Your servants.\n"
        "📚 Reference: Sunan Abi Dawud 5045"
    ),
    (
        "🤲 *Masnoon Dua — Seeking Forgiveness*\n"
        "أَسْتَغْفِرُ اللَّهَ وَأَتُوبُ إِلَيْهِ\n"
        "_Astaghfirullaha wa atoobu ilayh._\n"
        "🤍 Translation: I seek forgiveness from Allah "
        "and repent to Him.\n"
        "📚 Reference: Sahih al-Bukhari 6307"
    ),
    (
        "🤲 *Masnoon Dua — Protection*\n"
        "بِسْمِ اللَّهِ الَّذِي لَا يَضُرُّ مَعَ اسْمِهِ شَيْءٌ "
        "فِي الْأَرْضِ وَلَا فِي السَّمَاءِ وَهُوَ السَّمِيعُ الْعَلِيمُ\n"
        "_Bismillahil-ladhi la yadurru ma'asmihi shay'un "
        "fil-ardi wa la fis-sama'i wa huwas-sami'ul-'aleem._\n"
        "🤍 Translation: In the name of Allah, with whose name "
        "nothing can cause harm on earth or in heaven, "
        "and He is the All-Hearing, All-Knowing.\n"
        "📚 Reference: Sunan Abi Dawud 5088"
    ),
]

# ==============================================================
#         Morning reminder
# ==============================================================
MORNING_REMINDERS = [
    (
        "📖 *Quranic Ayat — Surah Al-Fatiha (1:2)*\n"
        "الْحَمْدُ لِلَّهِ رَبِّ الْعَالَمِينَ\n"
        "_Alhamdu lillahi Rabbil 'alameen._\n"
        "🤍 Translation: All praise is for Allah, Lord of all worlds."
    ),
    (
        "📖 *Quranic Ayat — Surah Ibrahim (14:7)*\n"
        "لَئِن شَكَرْتُمْ لَأَزِيدَنَّكُمْ\n"
        "_La'in shakartum la-azeedannakum._\n"
        "🤍 Translation: If you are grateful, I will surely increase you."
    ),
    (
        "📖 *Quranic Ayat — Surah Taha (20:114)*\n"
        "وَقُل رَّبِّ زِدْنِي عِلْمًا\n"
        "_Wa qur Rabbi zidni ilma._\n"
        "🤍 Translation: My Lord, increase me in knowledge."
    ),
    (
        "📖 *Quranic Ayat — Surah Al-Baqarah (2:201)*\n"
        "رَبَّنَا آتِنَا فِي الدُّنْيَا حَسَنَةً "
        "وَفِي الْآخِرَةِ حَسَنَةً وَقِنَا عَذَابَ النَّارِ\n"
        "_Rabbana atina fid-dunya hasanatan wa fil-akhirati "
        "hasanatan wa qina adhaban-nar._\n"
        "🤍 Translation: Our Lord, grant us good in this world "
        "and good in the Hereafter, and protect us from the Fire."
    ),
    (
        "🤲 *Morning Dua — Seeking Beneficial Knowledge*\n"
        "اللَّهُمَّ إِنِّي أَسْأَلُكَ عِلْمًا نَافِعًا "
        "وَرِزْقًا طَيِّبًا وَعَمَلًا مُتَقَبَّلًا\n"
        "_Allahumma inni as'aluka ilman nafi'an, "
        "wa rizqan tayyiban, wa amalan mutaqabbalan._\n"
        "🤍 Translation: O Allah, I ask You for beneficial knowledge, "
        "good provision and accepted deeds.\n"
        "📚 Reference: Sunan Ibn Majah 925"
    ),
    (
        "🤲 *Morning Dua — Protection*\n"
        "اللَّهُمَّ بِكَ أَصْبَحْنَا وَبِكَ أَمْسَيْنَا "
        "وَبِكَ نَحْيَا وَبِكَ نَمُوتُ وَإِلَيْكَ النُّشُورُ\n"
        "_Allahumma bika asbahna wa bika amsayna, "
        "wa bika nahya wa bika namootu wa ilaykan-nushoor._\n"
        "🤍 Translation: O Allah, by You we enter the morning "
        "and by You we enter the evening; by You we live and die, "
        "and to You is the resurrection.\n"
        "📚 Reference: Sunan Abi Dawud 5068"
    ),
]


def _sign(text: str) -> str:
    """Append the signature once. Safe to call on text that is already signed."""
    text = text.rstrip()
    if text.endswith(SIGNATURE):
        return text
    return f"{text}\n\n{SIGNATURE}"


def _daily_pick(items: list[str]) -> str:
    """Pick today's reminder (Pakistan date). Changes every day, but never between two
    calls on the same day, so the same notice is always built the same way."""
    return items[datetime.now(_PAKISTAN).toordinal() % len(items)]


ONLY_ADMINS = "🔒 *Admins only.* Only group admins can use this command."
ONLY_OWNER = "🔒 *Owner only.* Only the Master Owner can use this command."
NEED_ADMIN = (
    "⚠️ *I need to be a group admin to do that.*\n"
    "Please make me an admin, then try again."
)
SLOW_DOWN = "⏳ *One moment, please.* Wait a few seconds before trying again."
MISTAKES_NOTE = (
    "_⚠️ I can make mistakes. Please confirm important facts with your teacher._"
)


def intro(name: str) -> str:
    return (
        f"🤖 *{name} — Study Mate Assistant*\n"
        "I'm an AI assistant created by Abu Akasha. I help with study notes, files and "
        "assignments, and I keep this group disciplined."
    )


def greeting(name: str) -> str:
    return _sign(
        f"👋 *Hi, I'm {name}!*\n"
        "I'm an AI assistant created by Abu Akasha, here to help with your studies.\n"
        "Type *!help* to see what I can do."
    )


def help_text(name: str) -> str:
    low = name.lower()
    return _sign(
        f"{intro(name)}\n\n"
        "   📚 *Everyone*\n"
        "• *!help* — show this menu\n"
        "• *!status* — see this group's settings\n"
        "• *!notes <book code>* — pick Handouts, Midterm or Final Term files (e.g. !notes CS101)\n"
        "• *CS101 midterm* / *midterm CS101* / *CS101 handouts* / *finalterm files CS101* — no ! needed; "
        "name several books in one message, e.g. *CS101 MTH101 midterm files*\n"
        "• *!handouts <book code>* — handouts\n"
        "• *!midterm files <book code>* — midterm files\n"
        "• *!more* / *!stop* — after files are sent: get the next 5 files, or stop\n"
        "• *!finalterm files <book code>* — final term files\n"
        "• *!assignments <book code>* — assignments\n"
        "• *!ask <book code> <question>* — ask from the library notes (e.g. !ask CS301 what is a pointer?)\n\n"
        "   🛡️ *Group admins*\n"
        "• *!sticker on / off* — delete stickers and GIFs, warn the sender, and remove them after 5 warnings\n"
        "• *!groupstatus on / off* — delete group status posts, warn the sender, and remove them after 2 warnings\n"
        "• *!kick @member* — remove a member (mention them or reply to their message)\n"
        "• *!add 923001234567* — add a member by phone number, with the country code\n"
        "• *!close / !open* — only admins can write / everyone can write\n"
        "• *!warn @member* — give a member a warning (the 3rd warning removes them)\n"
        "• *!showwarn @member* — show all of a member's warnings\n"
        "• *!showallwarn* — list every member who has warnings in this group\n"
        "• *!resetwarn @member* — clear a member's warnings\n"
        "• *!grouptimer on / off / status / close 23:00 / open 07:00* — close and open the group daily\n"
        "• *!tagall <text>* — send an IMPORTANT announcement that notifies everyone\n\n"
        "   👑 *Master Owner only*\n"
        f"• *!{low} on / off* — switch me on or off in this group\n"
        "• *!ask on / off* — switch question answering on or off\n"
        "• *!chat on / off / status* — switch AI Chat on or off, or check it (owner and admins can chat with me)\n\n"
        f"{MISTAKES_NOTE}"
    )


# --- AK ON / OFF -------------------------------------------------------------------
def bot_on(name: str) -> str:
    return _sign(
        f"👑 *{name} is now ON!*\n\n"
        "🫡 *Boss Akasha ka hukam mil gaya!*\n"
        "🤖 AK duty par hazir hai — ab group ki 24/7 nigrani meri zimmedari! 🛡️\n"
        "⚡ Net naraz ho sakta hai, AK nahi! 😎\n\n"
        "📚 Type *!help* to see my commands."
    )


def bot_off(name: str) -> str:
    return _sign(
        f"⏸️ *{name} is now OFF!*\n\n"
        "🫡 *Boss Akasha ne duty se off kar diya!*\n"
        "😴 AK is going silent until further orders.\n"
        "👑 Only the *Master Owner* can bring me back online!"
    )


def already(name: str, on: bool) -> str:
    if on:
        return _sign(
            f"ℹ️ *{name} is already ON*\n"
            "I'm online and ready to help this group. Type *!help* to see what I can do."
        )
    return _sign(
        f"ℹ️ *{name} is already OFF*\n"
        "I'm paused in this group. Only the *Master Owner* can turn me back ON."
    )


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

    return _sign(
        f"📊 *{name} status*\n\n"
        f"• {name}: ✅ ON\n"
        f"• Questions (!ask): {'✅ ON' if ask_on else '⏸️ OFF'}\n"
        f"• AI Chat: {'✅ ON' if chat_on else '⏸️ OFF'}\n"
        f"• Stickers and GIFs: {rule(sticker_on)}\n"
        f"• Group status posts: {rule(gstatus_on)}\n"
        f"• I am a group admin: {'✅ yes' if bot_admin else '❌ no (I need it to delete or remove)'}"
    )


# --- moderation rules (stickers, group status) -------------------------------------
def rule_on(label: str, noun: str, bot_admin: bool) -> str:
    text = (
        f"🛡️ *{label} is now ON*\n"
        f"{noun} from members will be deleted and the sender warned."
    )
    if not bot_admin:
        text += (
            "\n\n⚠️ *I'm not a group admin yet,* so I can't delete anything. "
            "Please make me an admin."
        )
    return _sign(text)


def rule_off(label: str, noun: str) -> str:
    return _sign(f"✅ *{label} is now OFF*\n{noun} are allowed in this group.")


def rule_already(label: str, noun: str, on: bool) -> str:
    """State-aware reply for !sticker / !groupstatus when nothing needs to change."""
    if on:
        return _sign(
            f"ℹ️ *{label} is already ON*\n{noun} are already being deleted and warned."
        )
    return _sign(f"ℹ️ *{label} is already OFF*\n{noun} are already allowed.")


def rule_usage(command: str) -> str:
    return f"💡 Use *!{command} on* or *!{command} off*."


def warning(who: str, noun: str, count: int, limit: int) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⚠️ *GROUP WARNING*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"⚠️ *Warning {count}/{limit}:* {noun} are not allowed in this group.\n\n"
        "🚫 Please follow the group rules. Repeated violations can lead to removal."
    )


def groupstatus_warning(who: str, count: int, limit: int) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⚠️ *GROUP WARNING*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"⚠️ *Warning {count}/{limit}:* Group status posts are not allowed in this group.\n\n"
        f"🚫 Warning {limit} removes you from the group."
    )


def manual_warning(who: str, count: int, limit: int) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⚠️ *ADMIN WARNING*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"⚠️ *Warning {count}/{limit}:* You were warned by a group admin.\n\n"
        f"🚫 Warning {limit} removes you from the group. Please follow the group rules."
    )


def cannot_warn() -> str:
    return "🚫 I cannot warn myself, my owner or another group admin."


def member_not_found() -> str:
    return "🔎 I cannot find that member in this group."


# (kind, label, limit) in the order they are shown by !showwarn
WARNING_KINDS = (
    ("sticker", "Stickers / GIFs"),
    ("groupstatus", "Group status posts"),
    ("warn", "Admin warnings (!warn)"),
)


def member_warnings(who: str, counts: dict[str, int], limits: dict[str, int]) -> str:
    lines = [
        f"• {label}: *{counts.get(kind, 0)}/{limits[kind]}*"
        for kind, label in WARNING_KINDS
    ]
    total = sum(counts.get(kind, 0) for kind, _ in WARNING_KINDS)
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       📋 *MEMBER WARNINGS*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        + "\n".join(lines)
        + f"\n\n📊 *Total:* {total}"
    )


def no_warnings_for(who: str) -> str:
    return f"✅ @{who} has no warnings in this group."


def all_warnings(rows: list[tuple[str, dict[str, int]]], hidden: int) -> str:
    """rows: (display text of the member, {kind: count}), already sorted."""
    names = dict(WARNING_KINDS)
    lines = []
    for number, (who, counts) in enumerate(rows, start=1):
        parts = " | ".join(
            f"{names[kind]}: {counts[kind]}" for kind, _ in WARNING_KINDS if counts.get(kind)
        )
        lines.append(f"{number}. {who}\n    {parts}")
    text = (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       📋 *ALL WARNINGS*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n" + "\n".join(lines)
    )
    if hidden:
        text += f"\n\n…and {hidden} more member{'s' if hidden != 1 else ''}."
    return text


def no_warnings_in_group() -> str:
    return "✅ Nobody has any warnings in this group."


def warning_limit(who: str, limit: int) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🚨 *WARNING LIMIT REACHED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"📊 *Warnings:* {limit}/{limit}\n\n"
        "⛔ *Maximum warning limit reached!*\n"
        "🛡️ *Group Admins:* Admins, you can decide what to do next."
    )


def warnings_cleared(who: str) -> str:
    return (
        f"♻️ *Warning record cleared for @{who}!*\n"
        "😇 Congratulations! You're officially a good member again.\n"
        "😂 Don't make me regret this!"
    )


def need_target(command: str) -> str:
    return f"💡 Mention the member or reply to their message, then write *!{command}*."


def removed(who: str) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🚫 *MEMBER REMOVED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        "⚖️ *Action:* Removed from the group\n"
        "🛡️ *Reason:* Group rules violation\n\n"
        "👋 Better luck next time!"
    )


def added() -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🎉 *NEW MEMBER ADDED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "✅ *Added* the new member to the group.\n"
        "👋 *Welcome to the group!*\n\n"
        "📚 Stay active, learn and enjoy!\n"
        "🤝 We're glad to have you here."
    )


def add_usage() -> str:
    return "💡 Write the number with the country code, for example: *!add 923001234567*"


def group_closed() -> str:
    return _sign(
        "🔒 *The group is now closed.*\nOnly admins can send messages until it is opened again."
    )


def group_opened() -> str:
    return _sign("🔓 *The group is now open.*\nEveryone can send messages.")


def group_already_closed() -> str:
    """State-aware reply for !close when the group is already closed."""
    return _sign("ℹ️ *The group is already closed.*")


def group_already_open() -> str:
    """State-aware reply for !open when the group is already open."""
    return _sign("ℹ️ *The group is already open.*")


# --- questions and answers -------------------------------------------------
def ask_off() -> str:
    return "⏸️ *Question answering is turned off* in this group."


def ask_on() -> str:
    return _sign(
        "✅ *Questions are now ON!*\n"
        "📚 Use *!ask <book code> <question>* to ask from study materials.\n"
        "💡 Example: *!ask CS301 What is a pointer?*\n"
        "🔍 Answers are based on library notes, with source references included."
    )


def ask_switched_off() -> str:
    return _sign("⏸️ *Questions are now OFF* in this group.")


def ask_already(on: bool) -> str:
    """State-aware reply for !ask on / !ask off when nothing needs to change."""
    return _sign(f"ℹ️ *Question answering is already {'ON' if on else 'OFF'}.*")


def ask_usage() -> str:
    return "💡 Write your question after the command, for example:\n*!ask What is photosynthesis?*"


def ask_too_long(limit: int) -> str:
    return f"✂️ *That's a bit long.* Please keep your question under {limit} characters."


def answer(text: str, sources: list[tuple[int, str, int]]) -> str:
    # Not signed here: the caller may append a "still reading" note after this text.
    lines = [f"🤖 {text.strip()}", "", "📚 *Sources*"]
    lines += [f"[{number}] {title} — page {page}" for number, title, page in sources]
    lines += ["", MISTAKES_NOTE]
    return "\n".join(lines)


def not_found() -> str:
    return (
        "🔎 *I couldn't find this in the library notes,* so I won't guess.\n"
        "Try rephrasing your question, or ask your teacher. 📘"
    )


def trouble() -> str:
    return (
        "⚠️ *I'm having trouble right now.*\n"
        "Please try again in a moment. 🙏"
    )


# --- study materials -----------------------------------------------------------
NOTES_MENU_LINES = ("1. Handouts", "2. Midterm Files", "3. Final Term Files")


def notes_menu(book_code: str, minutes: int) -> str:
    return _sign(
        f"📚 *Study Material Menu — {book_code}*\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "  📘 *1. Handouts*\n"
        "  📝 *2. Midterm Files*\n"
        "  🎓 *3. Final Term Files*\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"💡 Reply with *1, 2 or 3* within {minutes} minutes to select."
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
        "⚠️ *That doesn't look like a book code.*\n"
        "Use letters and numbers only, for example *CS101*."
    )


def materials_missing(label: str, book_code: str) -> str:
    return (
        f"🔎 *No {label} Available — {book_code}*\n"
        "📚 Sorry, I couldn't find the requested study materials in the library.\n"
        "💡 Please check the book code and try again (e.g. *CS101*)."
    )


def drive_not_connected() -> str:
    return (
        "📚 *The study library isn't connected yet.*\n"
        "Please ask the Master Owner to finish the Google Drive setup."
    )


def drive_unavailable() -> str:
    return (
        "⚠️ *I couldn't reach the study library right now.*\n"
        "Please try again in a moment."
    )


def _files(count: int) -> str:
    return f"{count} file{'s' if count != 1 else ''}"


def too_many_books(limit: int) -> str:
    return (
        f"⚠️ *Please ask for up to {limit} books at a time.*\n"
        "Send the rest in a second message."
    )


OVERVIEW_MAX_CHARS = 3500  # WhatsApp allows more, but long lists are hard to read


def materials_overview(label: str, rows: list[tuple[str, list[str]]]) -> str:
    """The files found for each requested book, separated by book code in the order asked.
    `rows` is [(book code, file names)]; a book without files says so."""
    per_book = 12
    while True:
        blocks = []
        for number, (code, names) in enumerate(rows, start=1):
            if not names:
                blocks.append(f"*{number}. {code}*\n• Not available.")
                continue
            lines = [f"• {name}" for name in names[:per_book]]
            if len(names) > per_book:
                lines.append(f"• …and {len(names) - per_book} more")
            blocks.append(f"*{number}. {code}* · {_files(len(names))}\n" + "\n".join(lines))
        text = f"📚 *{label.upper()}* · {len(rows)} books\n\n" + "\n\n".join(blocks)
        if len(text) <= OVERVIEW_MAX_CHARS or per_book <= 1:
            return text
        per_book //= 2


def materials_sending(count: int, available: int, book_code: str) -> str:
    """Said just before a batch of files: how many go out now, out of how many are left."""
    return (
        f"⏳ Sending {count} of {available} file(s) for *{book_code}*\n"
        "Please wait..."
    )


def materials_progress(book_code: str, sent_now: int, left: int) -> str:
    """Said after a batch when more files are waiting (the More / Stop buttons go under it)."""
    return (
        f"✅ *{book_code}* · {_files(sent_now)} · {left} left\n\n"
        "👇 Tap the button or type *!more* (or *!stop*)"
    )


def more_button(count: int) -> str:
    return f"More {count} File{'s' if count != 1 else ''}"


STOP_BUTTON = "Stop"


def materials_stopped(sent: int, left: int) -> str:
    return (
        f"🛑 *Stopped.* {_files(sent)} shared, {_files(left)} not sent.\n"
        "Send the command again whenever you need them."
    )


def materials_done(
    who: str | None,
    book_code: str,
    label: str,
    count: int,
    missing: tuple[str, ...] | list[str] = (),
) -> str:
    """The closing message once every file has been shared, tagging who asked for them.
    `missing` are requested book codes that had no files."""
    tag = f"@{who}" if who else "Student"
    absent = f"⚠️ *Not available:* {', '.join(missing)}\n" if missing else ""
    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ✅ *FILES SHARED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Requested by:* {tag}\n"
        f"📚 *Course:* {book_code} · {label}\n"
        f"📁 *Files shared:* {count}\n"
        f"{absent}\n"
        "Your requested files have been shared successfully. "
        "Good luck with your studies! 🎓"
    )


def batch_expired() -> str:
    return (
        "⌛ *That file list has expired.*\n"
        "Please send the command again (for example *!midterm MTH202*)."
    )


def batch_not_yours() -> str:
    return (
        "🔒 These buttons belong to the person who asked for the files.\n"
        "Send your own command to get files."
    )


def batch_busy() -> str:
    return "⏳ I'm still sending the files. Please wait a moment."


def materials_more(hidden: int) -> str:
    return (
        f"📂 … and {hidden} more file{'s' if hidden != 1 else ''}. "
        "Ask an admin if you need them."
    )


def library_sending(title: str, book_code: str | None = None) -> str:
    """Caption for a file from Google Drive.

    ``title`` is accepted so existing callers keep working, but it is deliberately NOT
    shown: the caption must never reveal the original file name.
    """
    book = f"📘 *Book:* {book_code}\n" if book_code else ""  # only when several were asked for
    return _sign(
        "📚 *Fetched from AK's Library*\n\n"
        f"{book}"
    )


def library_failed() -> str:
    return (
        "⚠️ *I couldn't send that file right now.*\n"
        "Please try again in a moment."
    )


# --- AK AI Chat ---------------------------------------------------------------------
def chat_on() -> str:
    return _sign(
        "✅ *AI Chat is now ON* in this group.\n\n"
        "💬 I follow the group's conversation, but I only talk with my Master Owner and the "
        "group admins: say *AK, ...*, tag me, or reply to one of my messages.\n"
        "🧠 To follow the chat I remember recent messages for a few days.\n"
        "🔒 Other members can continue using the available commands."
    )


def chat_off() -> str:
    return _sign(
        "⏸️ *AI Chat is now OFF* in this group.\n"
        "🛑 I have stopped following the conversation."
    )


def chat_already(on: bool) -> str:
    return _sign(f"ℹ️ *AI Chat is already {'ON' if on else 'OFF'}* in this group.")


def chat_usage() -> str:
    return "💡 Use *!chat on*, *!chat off* or *!chat status*."


def chat_too_long(limit: int) -> str:
    return f"✂️ *That's a bit long.* Please keep your message under {limit} characters."


# --- !ask from Google Drive ---------------------------------------------------------
def ask_needs_book_code() -> str:
    return (
        "💡 *Please provide a book code with your question.*\n"
        "📝 Example: *!ask CS301 What is a pointer?*"
    )


def ask_no_book(book_code: str) -> str:
    return (
        f"🔎 *No Study Materials Found — {book_code}*\n"
        "📚 I couldn't find any notes for this book code in the library.\n"
        "💡 Please verify the book code or contact an admin for assistance."
    )


def ask_reading(book_code: str, count: int) -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       📚 *PREPARING YOUR ANSWER*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"📖 *Book Code:* {book_code}\n"
        f"📂 *Files:* {count}\n"
        "⏳ *Estimated Time:* 1–2 minutes\n\n"
        "🤖 AK is reviewing your study materials. Please wait!"
    )


def ask_unreadable(book_code: str) -> str:
    return (
        f"📄 *I couldn't read any text* in the files for *{book_code}* "
        "(they may be scanned images).\n"
        f"You can still get the files with *!handouts {book_code}*."
    )


def ask_still_reading(count: int) -> str:
    return (
        f"ℹ️ _I'm still reading {count} more file{'s' if count != 1 else ''} for this "
        "book. Ask again in a few minutes for a fuller answer._"
    )


# --- auto-kick (stickers and group status) --------------------------------------------
AUTOKICK_REASON = {
    "sticker": "sending stickers or GIFs",
    "groupstatus": "posting group status",
    "warn": "breaking the group rules",
}


def autokick_done(who: str, limit: int, kind: str = "sticker") -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🚨 *MEMBER REMOVED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"⚠️ *Warnings:* {limit}/{limit}\n"
        f"🚫 @{who} has been removed from the group after {limit} warnings "
        f"for {AUTOKICK_REASON[kind]}.\n\n"
        "🛡️ Please follow the group rules."
    )


def autokick_failed(
    who: str, limit: int, admins: list[str], kind: str = "sticker"
) -> str:
    tags = " ".join(f"@{a}" for a in admins)
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⚠️ *REMOVAL FAILED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👤 *Member:* @{who}\n"
        f"⚠️ *Warnings:* {limit}/{limit} for {AUTOKICK_REASON[kind]}\n"
        "❌ I could not remove them.\n\n"
        f"👮 *Group Admins:* {tags}\n"
        "🛠️ *Required Action:* Please remove them by hand.\n\n"
        "💡 AK needs group admin permissions to remove members."
    )


# --- daily group timer ----------------------------------------------------------------
def timer_usage() -> str:
    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "          ⏰ *GROUP TIMER*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "⚙️ *Available Commands:*\n\n"
        "🟢 *!grouptimer on* — Enable timer\n"
        "🔴 *!grouptimer off* — Disable timer\n"
        "📊 *!grouptimer status* — View timer status\n"
        "🔒 *!grouptimer close 23:00* — Set daily closing time\n"
        "🔓 *!grouptimer open 07:00* — Set daily opening time\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🕒 *Time Format:* 24-hour\n"
        "🇵🇰 *Timezone:* Pakistan Standard Time (PKT)"
    )


def timer_same_time() -> str:
    return "⚠️ *The closing and opening times must be different.*"


def timer_on(close: str, open_: str, bot_admin: bool) -> str:
    text = (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⏰ *GROUP TIMER ENABLED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "✅ *Group timer is ON*\n"
        f"🔒 *Daily Closing:* {close}\n"
        f"🔓 *Daily Opening:* {open_}\n"
        "🇵🇰 *Timezone:* Pakistan Standard Time (PKT)\n\n"
        "📌 *Schedule:* The timer will take effect at the next scheduled time."
    )
    if not bot_admin:
        text += (
            "\n\n⚠️ *Note:* AK needs group admin permissions "
            "to automatically close and reopen the group."
        )
    return _sign(text)


def timer_off() -> str:
    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "        ⏸️ *GROUP TIMER DISABLED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "🔴 *Status:* Inactive\n"
        "🔒 *Auto-Close:* Disabled\n"
        "🔓 *Auto-Open:* Disabled\n\n"
        "📌 The group will no longer open or close automatically."
    )


def timer_already(on: bool) -> str:
    """State-aware reply for !grouptimer on / off when nothing needs to change."""
    if on:
        return _sign(
            "┏━━━━━━━━━━━━━━━━━━━━┓\n"
            "       ℹ️ *TIMER ALREADY ACTIVE*\n"
            "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
            "✅ *Status:* Already ON\n"
            "📊 *Next Step:* Use *!grouptimer status* "
            "to view the closing and opening schedule."
        )
    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ℹ️ *TIMER ALREADY INACTIVE*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "⏸️ *Status:* Already OFF\n"
        "💡 *Next Step:* Use *!grouptimer on* to enable the timer."
    )


def timer_time_set(kind: str, value: str, enabled: bool) -> str:
    action = "Closing Time" if kind == "close" else "Opening Time"
    icon = "🔒" if kind == "close" else "🔓"

    text = (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⏰ *TIMER SCHEDULE UPDATED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"{icon} *{action}:* {value}\n"
        "🇵🇰 *Timezone:* Pakistan Standard Time (PKT)\n"
        f"⚙️ *Timer Status:* {'🟢 ON' if enabled else '🔴 OFF'}\n"
    )

    if not enabled:
        text += (
            "\n_The timer is OFF._\n"
            "💡 *Next Step:* Use *!grouptimer on* "
            "to activate the updated schedule."
        )
    else:
        text += "\n✅ The updated schedule will apply automatically."

    return _sign(text)


def timer_status(
    enabled: bool, close: str, open_: str, now_text: str, bot_admin: bool
) -> str:
    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "          ⏰ *GROUP TIMER STATUS*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"⚙️ *Timer Status:* {'🟢 ON' if enabled else '🔴 OFF'}\n"
        f"🔒 *Daily Closing:* {close}\n"
        f"🔓 *Daily Opening:* {open_}\n"
        f"🕒 *Current Time:* {now_text}\n"
        "🇵🇰 *Timezone:* Asia/Karachi (PKT)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🤖 I am a group admin: {'yes' if bot_admin else 'no (needed to open/close)'}\n"
        f"{'✅ I have permission to manage group access.' if bot_admin else '⚠️ Admin permission is required to automatically open or close the group.'}"
    )


# ===========================================================
#          Night and morning notices
# ===========================================================
def timer_closed_notice() -> str:
    reminder = _daily_pick(NIGHT_REMINDERS)

    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🌙 *GOOD NIGHT, EVERYONE!*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "🔒 *Group is now closed.*\n"
        "👮 Only admins can send messages until it reopens in the morning.\n\n"
        f"{reminder}\n\n"
        "🤍 May Allah bless you with peaceful sleep, "
        "protect you throughout the night and grant you "
        "a beautiful morning. Ameen!\n\n"
        "🌙 *Good night. Take care!*"
    )


def timer_opened_notice() -> str:
    reminder = _daily_pick(MORNING_REMINDERS)

    return _sign(
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       🌅 *GOOD MORNING, EVERYONE!*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        "🔓 *Group is now OPEN!*\n"
        "💬 Everyone can send messages again.\n\n"
        f"{reminder}\n\n"
        "🤍 May Allah bless your day with happiness, "
        "success, good health and beneficial knowledge.\n"
        "May He make every difficulty easy for you. Ameen!\n\n"
        "☀️ *Have a blessed and productive day!*"
    )


def timer_failed(admins: list[str], closing: bool) -> str:
    tags = " ".join(f"@{a}" for a in admins)
    action = "close" if closing else "open"

    return (
        "┏━━━━━━━━━━━━━━━━━━━━┓\n"
        "       ⚠️ *GROUP TIMER ACTION FAILED*\n"
        "┗━━━━━━━━━━━━━━━━━━━━┛\n\n"
        f"👮 *Group Admins:* {tags}\n"
        f"❌ I could not {action} the group automatically.\n\n"
        f"🛠️ *Required Action:* Please {action} the group manually.\n"
        "💡 Ensure AK has the required group admin permissions.\n\n"
        "🙏 Thank you for your cooperation."
    ).strip()


# --- !tagall ----------------------------------------------------------------------------
def tagall_usage() -> str:
    return "💡 Write your announcement after the command, for example:\n*!tagall Class starts at 9 tomorrow*"


def tagall_too_long(limit: int) -> str:
    return f"✂️ *That's a bit long.* Please keep the announcement under {limit} characters."


def tagall_wait() -> str:
    return "⏳ *An announcement was just sent.* Please wait a minute before sending another."


def tagall_failed() -> str:
    return "⚠️ *I could not send the announcement.* Please try again in a moment."


def announcement(text: str) -> str:
    """Only the bold heading and the admin's own text are visible.

    Deliberately unsigned: the words belong to the admin who wrote them, not to AK.
    """
    return f"*IMPORTANT Announcement*\n\n{text}"


# --- AI Chat: status, owner protection and media ---------------------------------------
def chat_status(on: bool, vision: bool, voice: bool, days: int) -> str:
    return _sign(
        "💬 *AI Chat status*\n\n"
        f"• Status: {'✅ ON' if on else '⏸️ OFF'}\n"
        "• I talk with: the Master Owner and group admins only\n"
        f"• Images and stickers: {'✅ can look' if vision else '⏸️ not set up'}\n"
        f"• Voice notes: {'✅ can listen' if voice else '⏸️ not set up'}\n"
        f"• Recent messages are remembered for {days} days"
    )


def owner_protected(call_name: str) -> str:
    return f"Nahi bhai! {call_name} mere Master Owner hain. Unki respect apni jagah! 😂❤️"


def vision_off() -> str:
    return "🖼️ *I can't look at pictures yet:* the vision model is not set up."


def voice_off() -> str:
    return "🎙️ *I can't listen to voice notes yet:* speech-to-text is not set up."


def voice_too_long(seconds: int) -> str:
    return f"🎙️ *That voice note is too long for me* (the limit is {seconds} seconds)."


def media_too_large() -> str:
    return "📎 *That file is too large* for me to open."


def media_unavailable() -> str:
    return (
        "📎 *I can't open that file any more* "
        "(it is too old, or WhatsApp no longer has it)."
    )


def media_failed() -> str:
    return "⚠️ *I could not understand that file.* Please try again in a moment."