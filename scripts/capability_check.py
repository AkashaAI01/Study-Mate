"""Day 2 capability checks: ask the Node adapter to do ONE WhatsApp action.

Run from the project root, for example:
    python scripts/capability_check.py state
    python scripts/capability_check.py recent
    python scripts/capability_check.py info --chat 1203...@g.us

A PASS only means the adapter and WhatsApp accepted the request. Always
look in the WhatsApp group to confirm it really happened, then note the
result in docs/decision-whatsapp.md.
"""

import argparse
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def connection() -> tuple[str, dict[str, str]]:
    """Read the adapter port and shared secret from the project's .env."""
    sys.path.insert(0, str(ROOT))
    from backend.config import settings

    base = f"http://127.0.0.1:{settings.adapter_port}"
    headers = {"X-Adapter-Secret": settings.adapter_shared_secret.get_secret_value()}
    return base, headers


def call(method: str, path: str, body: dict | None = None) -> bool:
    base, headers = connection()
    try:
        response = httpx.request(
            method, base + path, headers=headers, json=body, timeout=60
        )
    except httpx.HTTPError as err:
        print(f"RESULT: FAIL (cannot reach the adapter: {type(err).__name__})")
        print("Is `npm start` running in adapters/baileys?")
        return False
    try:
        data = response.json()
    except ValueError:
        data = {"raw": response.text[:200]}
    print(json.dumps(data, indent=2))
    ok = response.status_code == 200 and data.get("ok", True)
    print(f"\nRESULT: {'PASS' if ok else 'FAIL'} (HTTP {response.status_code})")
    if ok and method == "POST":
        print("Now LOOK in WhatsApp to confirm it really happened.")
    return bool(ok)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("state", help="is the adapter connected, which actions are on")
    sub.add_parser("recent", help="list recent message IDs (full IDs, keep private)")

    info = sub.add_parser("info", help="group name, size, and is the bot admin")
    info.add_argument("--chat", required=True)

    send = sub.add_parser("send", help="send a text message")
    send.add_argument("--chat", required=True)
    send.add_argument("--text", required=True)

    doc = sub.add_parser("doc", help="send a PDF from storage/uploads")
    doc.add_argument("--chat", required=True)
    doc.add_argument("--file", required=True)

    delete = sub.add_parser("delete", help="delete a message")
    delete.add_argument("--chat", required=True)
    delete.add_argument("--id", required=True)
    delete.add_argument("--participant", help="sender of the message (from `recent`)")
    delete.add_argument(
        "--mine", action="store_true", help="message was sent by the bot"
    )

    remove = sub.add_parser("remove", help="remove a member from a group")
    remove.add_argument("--chat", required=True)
    remove.add_argument("--member", required=True)
    remove.add_argument("--yes", action="store_true", help="confirm the removal")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "state":
        ok = call("GET", "/state")
    elif args.command == "recent":
        ok = call("GET", "/recent")
    elif args.command == "info":
        ok = call("POST", "/action/group_info", {"chat_id": args.chat})
    elif args.command == "send":
        ok = call(
            "POST", "/action/send_text", {"chat_id": args.chat, "text": args.text}
        )
    elif args.command == "doc":
        path = str(Path(args.file).resolve())
        ok = call(
            "POST", "/action/send_document", {"chat_id": args.chat, "file_path": path}
        )
    elif args.command == "delete":
        body = {"chat_id": args.chat, "message_id": args.id, "from_me": args.mine}
        if args.participant:
            body["participant"] = args.participant
        ok = call("POST", "/action/delete", body)
    else:  # remove
        if not args.yes:
            print(
                "RESULT: NOT RUN. Add --yes to confirm you really want to remove this member."
            )
            return 2
        ok = call(
            "POST", "/action/remove", {"chat_id": args.chat, "member_id": args.member}
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
