# Study Mate: WhatsApp decision record

Date: 2026-11-29. Status: draft. Items marked ⚠ must be confirmed by Abu Akasha before sign-off.

## 1. Decision

AK reaches existing WhatsApp groups of 500+ members through an **unofficial linked-device bridge (Baileys, Plan C)**, running as a thin Node adapter next to the Python backend. The official WhatsApp Business Cloud API is not used for groups.

Why:

- The official Groups API did not fit the goal in the Day 5 research: it needs an Official Business Account, third-party sources report a cap of 8 participants and groups created through the API only, and message deletion is listed as unsupported. ⚠ Confirm the limits on Meta's own Groups API page.
- Meta's Business Solution Terms restrict AI assistants whose main function is the AI itself, which a study Q&A bot may fall under. ⚠ Not confirmed with Meta.
- Baileys passed every capability test below on a separate test number.

## 2. Capability matrix (test number, test group of 3 members, bot is group admin)

All results below were reported by the project owner on 2026-11-29 after running `scripts/capability_check.py`. Raw outputs were not reviewed by the assistant.

| Capability | Needed for | Result |
|---|---|---|
| Connect test number by pairing code | Everything | PASS |
| Read group messages | Triggers, moderation, Q&A | PASS |
| Read personal-chat messages | Personal assistant | PASS |
| Send text into a group | Replies, announcements | PASS |
| Send a PDF into a group | Study materials | PASS |
| Detect member joins and leaves | Welcome messages | PASS |
| Detect whether the bot is a group admin | Delete and remove actions | PASS |
| Delete the bot's own message | Corrections | PASS |
| Delete another member's message (bot is admin) | Moderation | PASS |
| Remove a member (bot is admin) | Membership control | PASS |

Not tested yet:

- Adding a member.
- Groups of 500+ members, and how long-running sessions behave over days.
- Media size limits beyond the small test PDF.
- How many messages per minute trigger a restriction.
- Official Cloud API behavior (not needed for the current plan).

## 3. Risks accepted

- Baileys is unsupported by WhatsApp and may break the platform's terms. The number can be restricted or banned. ⚠ Owner to confirm acceptance in writing below.
- Baileys may stop working after a WhatsApp update. The version is pinned (7.0.0-rc14, a release candidate).
- The `auth/` session folder is a secret and must never be committed.

Mitigations in the design:

- A separate test number is used until the pilot decision.
- The backend only talks to the adapter through a small contract, so another channel can replace it.
- Every adapter action is off unless listed in `ADAPTER_ALLOW`.
- Replies are trigger-based and rate-limited per chat.

## 4. Moderation rule despite delete and remove working

Even though delete and remove work, AK keeps the roadmap's safe baseline: flag first, tell a human admin, act only after confirmation, keep a dry-run mode, an undo log and a global pause switch.

## 5. Fallbacks

- Plan D: the same backend on Telegram, if the number is restricted or the pilot cannot use WhatsApp.
- Plan E: admin-assist only (AK flags, humans act), available on any plan.
- The FakeAdapter and chat simulator keep backend work moving if WhatsApp is unavailable.

## 6. Go/no-go checklist

- [x] Webhook authenticated (shared secret between adapter and backend; Meta signatures do not apply to Plan C)
- [x] Personal receive tested
- [x] Group receive, send, PDF, join and leave, delete, remove tested
- [x] Plan and reasons written down
- [ ] ⚠ Policy question answered (Meta terms do not apply to an unofficial bridge, but WhatsApp's own terms do)
- [ ] ⚠ Which number is used for the pilot, and who confirmed the ban risk

## 7. Sign-off

Risk accepted by: Abu Akasha  Date: 29-11-2026

Pilot number: 03496447225 / other (circle one)