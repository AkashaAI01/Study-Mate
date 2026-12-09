import fs from "node:fs/promises";
import path from "node:path";

import { downloadMediaMessage, jidNormalizedUser } from "@whiskeysockets/baileys";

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
  if (path.extname(resolved).toLowerCase() !== ".pdf") {
    throw new ActionError(400, "bad_request", "only .pdf files can be sent");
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
    mimetype: "application/pdf",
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