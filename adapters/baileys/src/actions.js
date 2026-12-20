import fs from "node:fs/promises";
import path from "node:path";

import { downloadMediaMessage, generateWAMessageFromContent, jidNormalizedUser, proto } from "@whiskeysockets/baileys";

import { mediaPart, mediaStore } from "./media.js";

export class ActionError extends Error {
  constructor(status, code, detail) {
    super(detail || code);
    this.status = status;
    this.code = code;
  }
}

const GROUP_RE = /^[0-9]+(-[0-9]+)?@g\.us$/;
const USER_RE = /^[0-9]+(:[0-9]+)?@(s\.whatsapp\.net|lid)$/;
const MAX_TEXT_CHARS = 4000;
const MAX_CAPTION_CHARS = 1000;

function requireGroup(chatId) {
  if (typeof chatId !== "string" || !GROUP_RE.test(chatId)) {
    throw new ActionError(400, "bad_request", "chat_id must be a group ID ending in @g.us");
  }
  return chatId;
}

function requireChat(chatId) {
  const ok = typeof chatId === "string" && (GROUP_RE.test(chatId) || USER_RE.test(chatId));
  if (!ok) throw new ActionError(400, "bad_request", "chat_id is not a valid WhatsApp chat ID");
  return chatId;
}

function requireUser(id, name) {
  if (typeof id !== "string" || !USER_RE.test(id)) {
    throw new ActionError(400, "bad_request", `${name} is not a valid WhatsApp user ID`);
  }
  return id;
}

const MAX_MENTIONS = 20;
// WhatsApp groups hold at most 1024 people. Hidden mentions are used by !tagall.
const MAX_HIDDEN_MENTIONS = 1024;

export async function sendText(sock, { chat_id, text, mentions, hidden_mentions }) {
  requireChat(chat_id);
  if (typeof text !== "string" || !text.trim()) throw new ActionError(400, "bad_request", "text is required");
  if (text.length > MAX_TEXT_CHARS) throw new ActionError(400, "bad_request", `text is longer than ${MAX_TEXT_CHARS} characters`);
  const content = { text };
  if (mentions !== undefined) {
    if (!Array.isArray(mentions) || mentions.length > MAX_MENTIONS) {
      throw new ActionError(400, "bad_request", `mentions must be a list of at most ${MAX_MENTIONS} IDs`);
    }
    content.mentions = mentions.map((id) => requireUser(id, "mention"));
  }
  if (hidden_mentions !== undefined) {
    // People who are notified without being named in the text (Baileys puts the list in
    // the message's mentionedJid; the visible text does not need to contain @numbers).
    requireGroup(chat_id);
    if (!Array.isArray(hidden_mentions) || hidden_mentions.length > MAX_HIDDEN_MENTIONS) {
      throw new ActionError(400, "bad_request", `hidden_mentions must be a list of at most ${MAX_HIDDEN_MENTIONS} IDs`);
    }
    const hidden = hidden_mentions.map((id) => requireUser(id, "hidden mention"));
    content.mentions = [...new Set([...(content.mentions ?? []), ...hidden])];
  }
  const sent = await sock.sendMessage(chat_id, content);
  return { message_id: sent?.key?.id ?? null };
}

// What WhatsApp is told a file is. Any other extension is sent as a plain binary file.
const MIME_TYPES = {
  ".pdf": "application/pdf",
  ".doc": "application/msword",
  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ".xls": "application/vnd.ms-excel",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".ppt": "application/vnd.ms-powerpoint",
  ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ".txt": "text/plain",
  ".md": "text/markdown",
  ".csv": "text/csv",
  ".json": "application/json",
  ".xml": "application/xml",
  ".html": "text/html",
  ".rtf": "application/rtf",
  ".zip": "application/zip",
  ".rar": "application/vnd.rar",
  ".7z": "application/x-7z-compressed",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".gif": "image/gif",
  ".mp3": "audio/mpeg",
  ".mp4": "video/mp4",
  // source code (cpp, c, h, py, java, js, ...) has no official type: text/plain keeps it readable
  ".cpp": "text/plain",
  ".c": "text/plain",
  ".h": "text/plain",
  ".hpp": "text/plain",
  ".cc": "text/plain",
  ".py": "text/plain",
  ".java": "text/plain",
  ".js": "text/plain",
  ".sql": "text/plain",
};
const EXTENSION_RE = /^\.[a-z0-9]{1,10}$/;

export function mimeTypeFor(extension) {
  return MIME_TYPES[extension] ?? "application/octet-stream";
}

export async function sendDocument(sock, { chat_id, file_path, file_name, caption }, { filesDir, maxBytes }) {
  requireChat(chat_id);
  if (typeof file_path !== "string" || !file_path) throw new ActionError(400, "bad_request", "file_path is required");
  if (caption !== undefined && (typeof caption !== "string" || caption.length > MAX_CAPTION_CHARS)) {
    throw new ActionError(400, "bad_request", "caption must be a short string");
  }

  const resolved = path.resolve(file_path);
  const relative = path.relative(filesDir, resolved);
  if (relative.startsWith("..") || path.isAbsolute(relative)) {
    throw new ActionError(403, "forbidden_path", "file must be inside storage/uploads");
  }
  const extension = path.extname(resolved).toLowerCase();
  if (!EXTENSION_RE.test(extension)) {
    throw new ActionError(400, "bad_request", "the file needs a normal extension such as .pdf or .docx");
  }

  let stat;
  try {
    stat = await fs.stat(resolved);
  } catch {
    throw new ActionError(404, "file_not_found", "file does not exist");
  }
  if (!stat.isFile()) throw new ActionError(400, "bad_request", "file_path is not a file");
  if (stat.size > maxBytes) throw new ActionError(413, "file_too_large", `file is larger than ${maxBytes} bytes`);

  const sent = await sock.sendMessage(chat_id, {
    document: await fs.readFile(resolved),
    mimetype: mimeTypeFor(extension),
    fileName: file_name || path.basename(resolved),
    caption,
  });
  return { message_id: sent?.key?.id ?? null };
}

export async function deleteMessage(sock, { chat_id, message_id, participant, from_me }) {
  requireChat(chat_id);
  if (typeof message_id !== "string" || !message_id) throw new ActionError(400, "bad_request", "message_id is required");
  const key = { remoteJid: chat_id, id: message_id, fromMe: from_me === true };
  if (participant) {
    requireUser(participant, "participant");
    if (chat_id.endsWith("@g.us")) key.participant = participant;
  }
  await sock.sendMessage(chat_id, { delete: key });
  // "accepted" only means WhatsApp took the request; confirm by looking in the chat.
  return { accepted: true };
}

const MAX_EMOJI_CHARS = 16;

/** React to a message with an emoji, e.g. the ✅ AK puts on a command it accepted. */
export async function sendReaction(sock, { chat_id, message_id, emoji, participant, from_me }) {
  requireChat(chat_id);
  if (typeof message_id !== "string" || !message_id || message_id.length > 200) {
    throw new ActionError(400, "bad_request", "message_id must be a non-empty string");
  }
  if (typeof emoji !== "string" || !emoji || emoji.length > MAX_EMOJI_CHARS) {
    throw new ActionError(400, "bad_request", "emoji must be a short, non-empty string");
  }
  const key = { remoteJid: chat_id, id: message_id, fromMe: from_me === true };
  if (participant) {
    requireUser(participant, "participant");
    if (chat_id.endsWith("@g.us")) key.participant = participant;
  }
  await sock.sendMessage(chat_id, { react: { text: emoji, key } });
  return { accepted: true };
}

const MAX_BUTTONS = 3;
const MAX_BUTTON_TEXT = 25;
const MAX_FOOTER_CHARS = 60;
// A button's ID comes back to the backend as if the person had typed it, so it must be a
// plain command word such as "!more".
const BUTTON_ID_RE = /^![a-z]{2,20}$/;

/**
 * Send a message with tappable quick-reply buttons (the "↩ More 5 Files" / "↩ Stop" look).
 * Baileys has no ready-made call for this, so it builds a WhatsApp "native flow"
 * interactive message and relays it with the extra nodes WhatsApp expects. When a person
 * taps a button, normalize.js turns the tap into a text message holding the button ID.
 */
export async function sendButtons(sock, { chat_id, text, buttons, footer }) {
  requireChat(chat_id);
  if (typeof text !== "string" || !text.trim()) throw new ActionError(400, "bad_request", "text is required");
  if (text.length > MAX_TEXT_CHARS) throw new ActionError(400, "bad_request", `text is longer than ${MAX_TEXT_CHARS} characters`);
  if (footer !== undefined && (typeof footer !== "string" || footer.length > MAX_FOOTER_CHARS)) {
    throw new ActionError(400, "bad_request", `footer must be a string of at most ${MAX_FOOTER_CHARS} characters`);
  }
  if (!Array.isArray(buttons) || buttons.length < 1 || buttons.length > MAX_BUTTONS) {
    throw new ActionError(400, "bad_request", `buttons must be a list of 1 to ${MAX_BUTTONS} items`);
  }
  for (const button of buttons) {
    if (typeof button?.id !== "string" || !BUTTON_ID_RE.test(button.id)) {
      throw new ActionError(400, "bad_request", "each button id must be a command like !more");
    }
    if (typeof button.text !== "string" || !button.text.trim() || button.text.length > MAX_BUTTON_TEXT) {
      throw new ActionError(400, "bad_request", `each button text must be 1 to ${MAX_BUTTON_TEXT} characters`);
    }
  }

  const interactive = proto.Message.InteractiveMessage.create({
    body: proto.Message.InteractiveMessage.Body.create({ text }),
    footer: footer ? proto.Message.InteractiveMessage.Footer.create({ text: footer }) : undefined,
    header: proto.Message.InteractiveMessage.Header.create({ hasMediaAttachment: false }),
    nativeFlowMessage: proto.Message.InteractiveMessage.NativeFlowMessage.create({
      buttons: buttons.map((button) => ({
        name: "quick_reply",
        buttonParamsJson: JSON.stringify({ display_text: button.text, id: button.id }),
      })),
    }),
  });
  const message = generateWAMessageFromContent(
    chat_id,
    {
      viewOnceMessage: {
        message: {
          messageContextInfo: { deviceListMetadata: {}, deviceListMetadataVersion: 2 },
          interactiveMessage: interactive,
        },
      },
    },
    { userJid: sock.user?.id },
  );
  const additionalNodes = [
    {
      tag: "biz",
      attrs: {},
      content: [
        {
          tag: "interactive",
          attrs: { type: "native_flow", v: "1" },
          content: [{ tag: "native_flow", attrs: { v: "9", name: "mixed" } }],
        },
      ],
    },
  ];
  if (!chat_id.endsWith("@g.us")) additionalNodes.push({ tag: "bot", attrs: { biz_bot: "1" } });
  await sock.relayMessage(chat_id, message.message, { messageId: message.key.id, additionalNodes });
  return { message_id: message.key?.id ?? null };
}

export async function removeMember(sock, { chat_id, member_id }) {
  requireGroup(chat_id);
  requireUser(member_id, "member_id");
  const results = await sock.groupParticipantsUpdate(chat_id, [member_id], "remove");
  return { results: (results ?? []).map((r) => ({ status: r.status, jid: r.jid ?? null })) };
}

export async function addMember(sock, { chat_id, number }) {
  requireGroup(chat_id);
  const digits = String(number ?? "");
  if (!/^[0-9]{8,15}$/.test(digits)) {
    throw new ActionError(400, "bad_request", "number must be 8 to 15 digits with the country code, no + or spaces");
  }
  const results = await sock.groupParticipantsUpdate(chat_id, [`${digits}@s.whatsapp.net`], "add");
  return { results: (results ?? []).map((r) => ({ status: r.status, jid: r.jid ?? null })) };
}

export async function setGroupMessages(sock, { chat_id, closed }) {
  requireGroup(chat_id);
  if (typeof closed !== "boolean") throw new ActionError(400, "bad_request", "closed must be true or false");
  await sock.groupSettingUpdate(chat_id, closed ? "announcement" : "not_announcement");
  return { closed };
}

const MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024;

/** Download one remembered image, sticker or voice note and return it as base64. */
export async function downloadMedia(
  sock,
  { chat_id, message_id, max_bytes },
  { store = mediaStore, download = downloadMediaMessage } = {},
) {
  requireChat(chat_id);
  if (typeof message_id !== "string" || !message_id || message_id.length > 200) {
    throw new ActionError(400, "bad_request", "message_id must be a non-empty string");
  }
  if (!Number.isInteger(max_bytes) || max_bytes < 1 || max_bytes > MAX_DOWNLOAD_BYTES) {
    throw new ActionError(400, "bad_request", `max_bytes must be a whole number up to ${MAX_DOWNLOAD_BYTES}`);
  }
  const msg = store.get(chat_id, message_id);
  if (!msg) throw new ActionError(404, "media_not_found", "that media is no longer available");
  const part = mediaPart(msg.message);
  const declared = Number(part?.fileLength?.toNumber?.() ?? part?.fileLength ?? 0);
  if (declared > max_bytes) throw new ActionError(413, "too_large", "the file is larger than allowed");
  const buffer = await download(msg, "buffer", {}, { logger: sock.logger, reuploadRequest: sock.updateMediaMessage });
  if (buffer.length > max_bytes) throw new ActionError(413, "too_large", "the file is larger than allowed");
  return { mimetype: part?.mimetype ?? "", size: buffer.length, data_base64: buffer.toString("base64") };
}

export async function getGroupInfo(sock, { chat_id }) {
  requireGroup(chat_id);
  const meta = await sock.groupMetadata(chat_id);
  const normalize = (value) => (value ? jidNormalizedUser(value) : null);
  const botIds = new Set([sock.user?.id, sock.user?.lid].map(normalize).filter(Boolean));
  const people = meta.participants ?? [];
  const botIsAdmin = people.some(
    (p) => Boolean(p.admin) && [p.id, p.lid, p.phoneNumber].map(normalize).some((v) => v && botIds.has(v)),
  );
  return {
    chat_id: meta.id,
    subject: meta.subject,
    size: people.length,
    announce: Boolean(meta.announce),
    addressing_mode: meta.addressingMode ?? null,
    bot_is_admin: botIsAdmin,
    participants: people.map((p) => ({
      id: p.id,
      lid: p.lid ?? null,
      phone_number: p.phoneNumber ?? null,
      admin: p.admin ?? null,
    })),
  };
}