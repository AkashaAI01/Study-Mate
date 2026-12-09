import httpx
import pytest

from backend.whatsapp.adapter import AdapterError
from backend.whatsapp.baileys_adapter import BaileysAdapter


class FakeHttp:
    """Stands in for httpx.request and records what the adapter asked for."""

    def __init__(self, status=200, body=None):
        self.calls = []
        self.status = status
        self.body = body if body is not None else {"ok": True}

    def __call__(self, method, url, headers=None, json=None, timeout=None):
        self.calls.append((method, url, headers, json))
        return httpx.Response(self.status, json=self.body)


def make(monkeypatch, **kwargs):
    fake = FakeHttp(**kwargs)
    monkeypatch.setattr(httpx, "request", fake)
    return BaileysAdapter("http://127.0.0.1:3001/", "s3cret"), fake


def test_it_can_be_created():
    # Catches a missing method: abstract classes refuse to be instantiated.
    assert BaileysAdapter("http://x", "s")


def test_send_text_with_mentions(monkeypatch):
    adapter, fake = make(monkeypatch, body={"ok": True, "message_id": "M1"})
    assert adapter.send_text("1@g.us", "hi", ["2@lid"]) == "M1"
    method, url, headers, body = fake.calls[0]
    assert (method, url) == ("POST", "http://127.0.0.1:3001/action/send_text")
    assert headers == {"X-Adapter-Secret": "s3cret"}
    assert body == {"chat_id": "1@g.us", "text": "hi", "mentions": ["2@lid"]}


def test_send_text_without_mentions_leaves_the_field_out(monkeypatch):
    adapter, fake = make(monkeypatch)
    adapter.send_text("1@g.us", "hi")
    assert "mentions" not in fake.calls[0][3]


def test_hidden_mentions_are_sent_in_their_own_field(monkeypatch):
    adapter, fake = make(monkeypatch, body={"ok": True, "message_id": "M2"})
    ids = [f"{n}@lid" for n in range(300)]
    assert adapter.send_text("1@g.us", "hi", hidden_mentions=ids) == "M2"
    assert fake.calls[0][3] == {"chat_id": "1@g.us", "text": "hi", "hidden_mentions": ids}


def test_send_text_without_hidden_mentions_leaves_the_field_out(monkeypatch):
    adapter, fake = make(monkeypatch)
    adapter.send_text("1@g.us", "hi", ["2@lid"])
    assert "hidden_mentions" not in fake.calls[0][3]


def test_delete_message_sends_the_participant(monkeypatch):
    adapter, fake = make(monkeypatch)
    adapter.delete_message("1@g.us", "ABC", "2@lid")
    assert fake.calls[0][1].endswith("/action/delete")
    assert fake.calls[0][3] == {
        "chat_id": "1@g.us",
        "message_id": "ABC",
        "participant": "2@lid",
    }


def test_group_info_returns_the_adapters_answer(monkeypatch):
    adapter, _fake = make(
        monkeypatch, body={"ok": True, "bot_is_admin": True, "participants": []}
    )
    assert adapter.group_info("1@g.us")["bot_is_admin"] is True


def test_errors_become_adapter_errors(monkeypatch):
    adapter, _ = make(
        monkeypatch, status=403, body={"ok": False, "error": "action_disabled"}
    )
    with pytest.raises(AdapterError, match="action_disabled"):
        adapter.delete_message("1@g.us", "ABC")

    def unreachable(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "request", unreachable)
    with pytest.raises(AdapterError, match="cannot reach"):
        adapter.send_text("1@g.us", "hi")


def test_bot_ids_are_cached(monkeypatch):
    adapter, fake = make(monkeypatch, body={"bot_ids": ["1@s.whatsapp.net", "2@lid"]})
    assert adapter.bot_ids() == ["1@s.whatsapp.net", "2@lid"]
    adapter.bot_ids()
    assert len(fake.calls) == 1


def test_remove_add_and_close_use_the_right_actions(monkeypatch):
    adapter, fake = make(
        monkeypatch, body={"ok": True, "results": [{"status": "200", "jid": "1@lid"}]}
    )
    assert adapter.remove_member("1@g.us", "1@lid") == [
        {"status": "200", "jid": "1@lid"}
    ]
    assert adapter.add_member("1@g.us", "923001234567") == [
        {"status": "200", "jid": "1@lid"}
    ]
    adapter.set_group_closed("1@g.us", True)
    assert [call[1].rsplit("/", 1)[1] for call in fake.calls] == [
        "remove",
        "add",
        "group_settings",
    ]
    assert fake.calls[0][3] == {"chat_id": "1@g.us", "member_id": "1@lid"}
    assert fake.calls[1][3] == {"chat_id": "1@g.us", "number": "923001234567"}
    assert fake.calls[2][3] == {"chat_id": "1@g.us", "closed": True}


def test_send_document_sends_the_path_name_and_caption(monkeypatch):
    adapter, fake = make(monkeypatch, body={"ok": True, "message_id": "D1"})
    assert (
        adapter.send_document("1@g.us", "/x/y.pdf", "Notes.pdf", "Here you go") == "D1"
    )
    assert fake.calls[0][1].endswith("/action/send_document")
    assert fake.calls[0][3] == {
        "chat_id": "1@g.us",
        "file_path": "/x/y.pdf",
        "file_name": "Notes.pdf",
        "caption": "Here you go",
    }

# ---- download_media ----------------------------------------------------------------------
def test_download_media_asks_for_one_file_and_decodes_it(monkeypatch):
    import base64

    from backend.whatsapp.adapter import MediaFile

    payload = {"ok": True, "mimetype": "audio/ogg; codecs=opus", "size": 5, "data_base64": base64.b64encode(b"OggS!").decode()}
    adapter, fake = make(monkeypatch, body=payload)
    assert adapter.download_media("1@g.us", "M1", 1000) == MediaFile(b"OggS!", "audio/ogg; codecs=opus")
    method, url, headers, body = fake.calls[0]
    assert (method, url) == ("POST", "http://127.0.0.1:3001/action/download_media")
    assert body == {"chat_id": "1@g.us", "message_id": "M1", "max_bytes": 1000}
    assert headers["X-Adapter-Secret"] == "s3cret" or "s3cret" in str(headers)


def test_download_media_rejects_unreadable_or_oversized_answers(monkeypatch):
    adapter, _ = make(monkeypatch, body={"ok": True, "mimetype": "x", "data_base64": "###not base64###"})
    with pytest.raises(AdapterError, match="unreadable media"):
        adapter.download_media("1@g.us", "M1", 1000)
    adapter, _ = make(monkeypatch, body={"ok": True, "mimetype": "x"})
    with pytest.raises(AdapterError, match="unreadable media"):
        adapter.download_media("1@g.us", "M1", 1000)
    import base64

    big = {"ok": True, "mimetype": "x", "data_base64": base64.b64encode(b"x" * 50).decode()}
    adapter, _ = make(monkeypatch, body=big)
    with pytest.raises(AdapterError, match="larger than allowed"):
        adapter.download_media("1@g.us", "M1", 10)


def test_download_media_reports_the_adapters_refusals(monkeypatch):
    adapter, _ = make(monkeypatch, status=404, body={"ok": False, "error": "media_not_found", "message": "gone"})
    with pytest.raises(AdapterError):
        adapter.download_media("1@g.us", "M1", 1000)