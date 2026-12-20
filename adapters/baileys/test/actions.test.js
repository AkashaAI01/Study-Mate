import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  ActionError,
  deleteMessage,
  getGroupInfo,
  removeMember,
  sendButtons,
  sendDocument,
  sendReaction,
  sendText,
} from "../src/actions.js";

const GROUP = "120363000000000000@g.us";
const MEMBER = "111222333444555@lid";

function fakeSock(overrides = {}) {
  const calls = [];
  return {
    calls,
    user: { id: "923496447225:7@s.whatsapp.net", lid: "777888999@lid" },
    sendMessage: async (jid, content) => {
      calls.push({ jid, content });
      return { key: { id: "SENT1" } };
    },
    groupParticipantsUpdate: async (jid, members, action) => {
      calls.push({ jid, members, action });
      return [{ status: "200", jid: members[0] }];
    },
    groupMetadata: async () => ({
      id: GROUP,
      subject: "Test group",
      announce: false,
      addressingMode: "lid",
      participants: [
        { id: "777888999@lid", lid: "777888999@lid", phoneNumber: "923496447225@s.whatsapp.net", admin: "admin" },
        { id: MEMBER, lid: MEMBER, admin: null },
      ],
    }),
    ...overrides,
  };
}

async function rejects(promise, status, code) {
  await assert.rejects(promise, (err) => err instanceof ActionError && err.status === status && err.code === code);
}

test("sendText sends and returns the message id", async () => {
  const sock = fakeSock();
  assert.deepEqual(await sendText(sock, { chat_id: GROUP, text: "hi" }), { message_id: "SENT1" });
  assert.deepEqual(sock.calls[0], { jid: GROUP, content: { text: "hi" } });
});

test("sendText rejects bad chat ids, empty and oversized text", async () => {
  const sock = fakeSock();
  await rejects(sendText(sock, { chat_id: "nope", text: "hi" }), 400, "bad_request");
  await rejects(sendText(sock, { chat_id: GROUP, text: "  " }), 400, "bad_request");
  await rejects(sendText(sock, { chat_id: GROUP, text: "x".repeat(4001) }), 400, "bad_request");
  assert.equal(sock.calls.length, 0);
});

test("sendDocument only reads files inside the allowed folder", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ak-"));
  await fs.writeFile(path.join(dir, "notes.pdf"), "%PDF-1.4 test");
  await fs.writeFile(path.join(dir, "noextension"), "text");
  const opts = { filesDir: dir, maxBytes: 100 };
  const sock = fakeSock();

  const ok = await sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "notes.pdf") }, opts);
  assert.equal(ok.message_id, "SENT1");
  assert.equal(sock.calls[0].content.mimetype, "application/pdf");
  assert.equal(sock.calls[0].content.fileName, "notes.pdf");

  await rejects(sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "..", "secret.pdf") }, opts), 403, "forbidden_path");
  await rejects(sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "noextension") }, opts), 400, "bad_request");
  await rejects(sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "missing.pdf") }, opts), 404, "file_not_found");
  await rejects(sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "notes.pdf") }, { filesDir: dir, maxBytes: 3 }), 413, "file_too_large");
});

test("deleteMessage builds the right key", async () => {
  const sock = fakeSock();
  await deleteMessage(sock, { chat_id: GROUP, message_id: "M1", participant: MEMBER });
  assert.deepEqual(sock.calls[0].content.delete, { remoteJid: GROUP, id: "M1", fromMe: false, participant: MEMBER });
  await deleteMessage(sock, { chat_id: GROUP, message_id: "M2", from_me: true });
  assert.deepEqual(sock.calls[1].content.delete, { remoteJid: GROUP, id: "M2", fromMe: true });
  await rejects(deleteMessage(sock, { chat_id: GROUP }), 400, "bad_request");
});

test("removeMember needs a group and a valid member id", async () => {
  const sock = fakeSock();
  const result = await removeMember(sock, { chat_id: GROUP, member_id: MEMBER });
  assert.deepEqual(result, { results: [{ status: "200", jid: MEMBER }] });
  assert.equal(sock.calls[0].action, "remove");
  await rejects(removeMember(sock, { chat_id: "923001234567@s.whatsapp.net", member_id: MEMBER }), 400, "bad_request");
  await rejects(removeMember(sock, { chat_id: GROUP, member_id: "bad" }), 400, "bad_request");
});

test("getGroupInfo detects that the bot is admin even when IDs differ in form", async () => {
  const info = await getGroupInfo(fakeSock(), { chat_id: GROUP });
  assert.equal(info.bot_is_admin, true);
  assert.equal(info.size, 2);
  assert.equal(info.participants[1].admin, null);
});

test("getGroupInfo reports bot_is_admin false when the bot is a plain member", async () => {
  const sock = fakeSock({
    groupMetadata: async () => ({
      id: GROUP,
      subject: "x",
      participants: [{ id: "777888999@lid", lid: "777888999@lid", admin: null }],
    }),
  });
  assert.equal((await getGroupInfo(sock, { chat_id: GROUP })).bot_is_admin, false);
});

test("hidden mentions notify people without putting them in the text", async () => {
  const sock = fakeSock();
  const everyone = Array.from({ length: 300 }, (_, n) => `${100000 + n}@lid`);
  await sendText(sock, { chat_id: GROUP, text: "*IMPORTANT Announcement*\n\nHello", hidden_mentions: everyone });
  const { content } = sock.calls[0];
  assert.equal(content.text, "*IMPORTANT Announcement*\n\nHello"); // the text is untouched
  assert.equal(content.text.includes("@"), false);
  assert.deepEqual(content.mentions, everyone); // far more than the 20 allowed for visible mentions
});

test("hidden mentions are combined with visible ones without duplicates", async () => {
  const sock = fakeSock();
  await sendText(sock, { chat_id: GROUP, text: "@x hi", mentions: [MEMBER], hidden_mentions: [MEMBER, "999@lid"] });
  assert.deepEqual(sock.calls[0].content.mentions, [MEMBER, "999@lid"]);
});

test("hidden mentions are checked: groups only, a list of valid IDs, at most 1024", async () => {
  const sock = fakeSock();
  await rejects(sendText(sock, { chat_id: "923001234567@s.whatsapp.net", text: "hi", hidden_mentions: [MEMBER] }), 400, "bad_request");
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", hidden_mentions: "x" }), 400, "bad_request");
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", hidden_mentions: ["nope"] }), 400, "bad_request");
  const tooMany = Array.from({ length: 1025 }, (_, n) => `${n + 1}@lid`);
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", hidden_mentions: tooMany }), 400, "bad_request");
  const maximum = tooMany.slice(0, 1024);
  await sendText(sock, { chat_id: GROUP, text: "hi", hidden_mentions: maximum });
  assert.equal(sock.calls.at(-1).content.mentions.length, 1024);
  assert.equal(sock.calls.length, 1); // the refused requests sent nothing
});

test("visible mentions are still limited to 20", async () => {
  const sock = fakeSock();
  const many = Array.from({ length: 21 }, (_, n) => `${n + 1}@lid`);
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", mentions: many }), 400, "bad_request");
});

test("sendText passes valid mentions and rejects bad ones", async () => {
  const sock = fakeSock();
  await sendText(sock, { chat_id: GROUP, text: "@x warning", mentions: [MEMBER] });
  assert.deepEqual(sock.calls[0].content, { text: "@x warning", mentions: [MEMBER] });
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", mentions: ["nope"] }), 400, "bad_request");
  await rejects(sendText(sock, { chat_id: GROUP, text: "hi", mentions: "x" }), 400, "bad_request");
});

import { addMember, downloadMedia, setGroupMessages } from "../src/actions.js";
import { createMediaStore } from "../src/media.js";

test("addMember builds the phone-number ID and returns WhatsApp's answers", async () => {
  const sock = fakeSock();
  const result = await addMember(sock, { chat_id: GROUP, number: "923001234567" });
  assert.deepEqual(sock.calls[0], { jid: GROUP, members: ["923001234567@s.whatsapp.net"], action: "add" });
  assert.deepEqual(result, { results: [{ status: "200", jid: "923001234567@s.whatsapp.net" }] });
});

test("addMember rejects numbers that are not full international digits", async () => {
  const sock = fakeSock();
  for (const number of ["0300 1234567", "+923001234567", "03001234567x", "123", undefined]) {
    await rejects(addMember(sock, { chat_id: GROUP, number }), 400, "bad_request");
  }
  await rejects(addMember(sock, { chat_id: "923001234567@s.whatsapp.net", number: "923001234567" }), 400, "bad_request");
  assert.equal(sock.calls.length, 0);
});

test("setGroupMessages closes and opens the group", async () => {
  const calls = [];
  const sock = { groupSettingUpdate: async (jid, mode) => calls.push([jid, mode]) };
  assert.deepEqual(await setGroupMessages(sock, { chat_id: GROUP, closed: true }), { closed: true });
  await setGroupMessages(sock, { chat_id: GROUP, closed: false });
  assert.deepEqual(calls, [[GROUP, "announcement"], [GROUP, "not_announcement"]]);
  await rejects(setGroupMessages(sock, { chat_id: GROUP, closed: "yes" }), 400, "bad_request");
});
// ---- download_media -------------------------------------------------------------------------
function storeWith(message) {
  const store = createMediaStore();
  store.remember({ key: { remoteJid: GROUP, id: "M1" }, message });
  return store;
}

test("download_media returns the remembered file as base64", async () => {
  const store = storeWith({ audioMessage: { mimetype: "audio/ogg; codecs=opus", fileLength: 5 } });
  const seen = [];
  const download = async (msg, type, options, ctx) => {
    seen.push({ id: msg.key.id, type, reupload: typeof ctx.reuploadRequest });
    return Buffer.from("OggS!");
  };
  const sock = { updateMediaMessage: () => {}, logger: {} };
  const result = await downloadMedia(sock, { chat_id: GROUP, message_id: "M1", max_bytes: 1000 }, { store, download });
  assert.deepEqual(result, { mimetype: "audio/ogg; codecs=opus", size: 5, data_base64: Buffer.from("OggS!").toString("base64") });
  assert.deepEqual(seen, [{ id: "M1", type: "buffer", reupload: "function" }]);
});

test("download_media refuses what is unknown, expired or too big, before wasting a download", async () => {
  const store = storeWith({ imageMessage: { mimetype: "image/jpeg", fileLength: 5000 } });
  let downloads = 0;
  const download = async () => {
    downloads += 1;
    return Buffer.alloc(10);
  };
  const sock = { logger: {} };
  await rejects(downloadMedia(sock, { chat_id: GROUP, message_id: "NOPE", max_bytes: 100 }, { store, download }), 404, "media_not_found");
  await rejects(downloadMedia(sock, { chat_id: "120363000000000001@g.us", message_id: "M1", max_bytes: 100 }, { store, download }), 404, "media_not_found");
  await rejects(downloadMedia(sock, { chat_id: GROUP, message_id: "M1", max_bytes: 100 }, { store, download }), 413, "too_large");
  assert.equal(downloads, 0); // the declared size was already too large
  const liar = storeWith({ imageMessage: { mimetype: "image/jpeg", fileLength: 1 } });
  const big = async () => Buffer.alloc(500);
  await rejects(downloadMedia(sock, { chat_id: GROUP, message_id: "M1", max_bytes: 100 }, { store: liar, download: big }), 413, "too_large");
});

test("download_media checks its inputs", async () => {
  const store = storeWith({ imageMessage: {} });
  const download = async () => Buffer.alloc(1);
  const sock = { logger: {} };
  const bad = (body) => downloadMedia(sock, body, { store, download });
  await rejects(bad({ chat_id: "nope", message_id: "M1", max_bytes: 10 }), 400, "bad_request");
  await rejects(bad({ chat_id: GROUP, message_id: "", max_bytes: 10 }), 400, "bad_request");
  await rejects(bad({ chat_id: GROUP, message_id: 5, max_bytes: 10 }), 400, "bad_request");
  await rejects(bad({ chat_id: GROUP, message_id: "M1", max_bytes: 0 }), 400, "bad_request");
  await rejects(bad({ chat_id: GROUP, message_id: "M1", max_bytes: 1.5 }), 400, "bad_request");
  await rejects(bad({ chat_id: GROUP, message_id: "M1", max_bytes: 31 * 1024 * 1024 }), 400, "bad_request");
});

test("sendReaction puts an emoji on a group message, naming who wrote it", async () => {
  const sock = fakeSock();
  const result = await sendReaction(sock, { chat_id: GROUP, message_id: "MSG1", emoji: "✅", participant: MEMBER });
  assert.deepEqual(result, { accepted: true });
  assert.deepEqual(sock.calls[0], {
    jid: GROUP,
    content: { react: { text: "✅", key: { remoteJid: GROUP, id: "MSG1", fromMe: false, participant: MEMBER } } },
  });
});

test("sendReaction rejects a bad chat, message id, emoji or participant", async () => {
  const sock = fakeSock();
  await rejects(sendReaction(sock, { chat_id: "nope", message_id: "M", emoji: "✅" }), 400, "bad_request");
  await rejects(sendReaction(sock, { chat_id: GROUP, message_id: "", emoji: "✅" }), 400, "bad_request");
  await rejects(sendReaction(sock, { chat_id: GROUP, message_id: "M", emoji: "" }), 400, "bad_request");
  await rejects(sendReaction(sock, { chat_id: GROUP, message_id: "M", emoji: "x".repeat(17) }), 400, "bad_request");
  await rejects(sendReaction(sock, { chat_id: GROUP, message_id: "M", emoji: "✅", participant: "bad" }), 400, "bad_request");
  assert.equal(sock.calls.length, 0);
});

function buttonSock() {
  const relayed = [];
  return {
    relayed,
    user: { id: "923496447225:7@s.whatsapp.net" },
    relayMessage: async (jid, message, options) => {
      relayed.push({ jid, message, options });
      return options.messageId;
    },
  };
}

const BUTTONS = [
  { id: "!more", text: "More 5 Files" },
  { id: "!stop", text: "Stop" },
];

test("sendButtons relays a quick-reply message with the extra nodes WhatsApp expects", async () => {
  const sock = buttonSock();
  const result = await sendButtons(sock, { chat_id: GROUP, text: "MGT201 · 5 files · 8 left", buttons: BUTTONS, footer: "AK" });
  assert.ok(result.message_id);
  const { jid, message, options } = sock.relayed[0];
  assert.equal(jid, GROUP);
  assert.equal(options.messageId, result.message_id);
  const interactive = message.viewOnceMessage.message.interactiveMessage;
  assert.equal(interactive.body.text, "MGT201 · 5 files · 8 left");
  assert.equal(interactive.footer.text, "AK");
  const names = interactive.nativeFlowMessage.buttons.map((b) => b.name);
  assert.deepEqual(names, ["quick_reply", "quick_reply"]);
  const first = JSON.parse(interactive.nativeFlowMessage.buttons[0].buttonParamsJson);
  assert.deepEqual(first, { display_text: "More 5 Files", id: "!more" });
  assert.equal(options.additionalNodes[0].tag, "biz");
  assert.equal(options.additionalNodes.length, 1); // the extra "bot" node is only for private chats
});

test("sendButtons adds the private-chat node only outside groups", async () => {
  const sock = buttonSock();
  await sendButtons(sock, { chat_id: "923001234567@s.whatsapp.net", text: "hi", buttons: BUTTONS });
  assert.deepEqual(sock.relayed[0].options.additionalNodes.map((n) => n.tag), ["biz", "bot"]);
});

test("sendButtons rejects empty text, too many buttons and buttons that are not commands", async () => {
  const sock = buttonSock();
  await rejects(sendButtons(sock, { chat_id: GROUP, text: " ", buttons: BUTTONS }), 400, "bad_request");
  await rejects(sendButtons(sock, { chat_id: GROUP, text: "x", buttons: [] }), 400, "bad_request");
  await rejects(sendButtons(sock, { chat_id: GROUP, text: "x", buttons: [...BUTTONS, ...BUTTONS] }), 400, "bad_request");
  await rejects(sendButtons(sock, { chat_id: GROUP, text: "x", buttons: [{ id: "kick", text: "Kick" }] }), 400, "bad_request");
  await rejects(sendButtons(sock, { chat_id: GROUP, text: "x", buttons: [{ id: "!more", text: "y".repeat(26) }] }), 400, "bad_request");
  await rejects(sendButtons(sock, { chat_id: GROUP, text: "x", buttons: BUTTONS, footer: "f".repeat(61) }), 400, "bad_request");
  assert.equal(sock.relayed.length, 0);
});


test("sendDocument sends Word, text, code and unknown formats with a fitting mimetype", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ak-"));
  const expected = {
    "notes.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "readme.txt": "text/plain",
    "main.cpp": "text/plain",
    "data.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "backup.xyz": "application/octet-stream",
  };
  const sock = fakeSock();
  for (const name of Object.keys(expected)) {
    await fs.writeFile(path.join(dir, name), "content");
    await sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, name), file_name: name }, { filesDir: dir, maxBytes: 100 });
  }
  assert.deepEqual(
    sock.calls.map((c) => [c.content.fileName, c.content.mimetype]),
    Object.entries(expected),
  );
});

test("sendDocument accepts a file of up to 60 MB", async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "ak-"));
  await fs.writeFile(path.join(dir, "big.pdf"), Buffer.alloc(1024));
  const sock = fakeSock();
  const sixtyMb = 60 * 1024 * 1024;
  const result = await sendDocument(sock, { chat_id: GROUP, file_path: path.join(dir, "big.pdf") }, { filesDir: dir, maxBytes: sixtyMb });
  assert.equal(result.message_id, "SENT1");
});