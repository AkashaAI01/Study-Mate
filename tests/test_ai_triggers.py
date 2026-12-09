"""When does a message count as being addressed to AK?"""

import pytest

from backend.services.ai_assistant import is_addressed_to_ak, memory_text
from backend.whatsapp.events import IncomingEvent

BOTS = {"777888999", "923496447225"}


def event(text="", **fields) -> IncomingEvent:
    return IncomingEvent(event_type="message", chat_id="g@g.us", is_group=True, text=text, **fields)


@pytest.mark.parametrize(
    "text",
    [
        "AK, tum batao kal holiday hai?",
        "Ak kya haal hai",
        "ak: sun",
        "AK",
        "ok AK, kya kehte ho?",
        "@Ali AK isko roast karo 😂",
        "@Ahmed @Sara AK birthday wish karo",
        "  AK   hello",
        "hey ak what do you think",
    ],
)
def test_the_name_near_the_start_addresses_ak(text):
    assert is_addressed_to_ak(event(text), text, BOTS, "AK")


@pytest.mark.parametrize(
    "text",
    [
        "Kal university mein kya scene hai?",
        "AK-47 is a rifle",
        "kal ek ladka aaya tha aur uske baad meri dosti ho gayi AK",  # the name is far from the start
        "Pakistan",
        "bakar bakar",
        "",
        "@Ali kya haal hai",
    ],
)
def test_other_text_does_not_address_ak(text):
    assert not is_addressed_to_ak(event(text), text, BOTS, "AK")


def test_tagging_ak_or_replying_to_it_addresses_it():
    assert is_addressed_to_ak(event("hi", mentioned_ids=["777888999@lid"]), "hi", BOTS, "AK")
    assert is_addressed_to_ak(event("hi", mentioned_ids=["923496447225@s.whatsapp.net"]), "hi", BOTS, "AK")
    assert is_addressed_to_ak(event("ok", quoted_sender_id="777888999@lid"), "ok", BOTS, "AK")
    assert not is_addressed_to_ak(event("ok", mentioned_ids=["111@lid"]), "ok", BOTS, "AK")
    assert not is_addressed_to_ak(event("ok", quoted_sender_id="111@lid"), "ok", BOTS, "AK")


def test_the_agent_name_is_not_hard_coded():
    assert is_addressed_to_ak(event("Study, help"), "Study, help", BOTS, "Study")
    assert not is_addressed_to_ak(event("AK, help"), "AK, help", BOTS, "Study")


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"message_type": "text", "text": "hello"}, "hello"),
        ({"message_type": "text", "text": "  "}, None),
        ({"message_type": "image", "text": "my cat"}, "[image] my cat"),
        ({"message_type": "image"}, "[image]"),
        ({"message_type": "sticker"}, "[sticker]"),
        ({"message_type": "sticker", "media_animated": True}, "[animated sticker]"),
        ({"message_type": "gif"}, "[GIF]"),
        ({"message_type": "audio", "is_voice_note": True, "media_seconds": 12}, "[voice note, 12s]"),
        ({"message_type": "audio"}, "[audio]"),
        ({"message_type": "video", "text": "trip"}, "[video] trip"),
        ({"message_type": "document", "text": "notes"}, "[document] notes"),
        ({"message_type": "group_status"}, None),
        ({"message_type": "other"}, None),
    ],
)
def test_what_is_remembered_for_each_kind_of_message(fields, expected):
    assert memory_text(event(**fields) if "text" in fields else event("", **fields)) == expected