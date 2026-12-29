import { normalizeMessageContent } from "@whiskeysockets/baileys";

/** Hide a WhatsApp ID or phone number so only the last 4 digits remain. */
export function maskId(jid) {
  if (!jid) return "unknown";
  const base = String(jid).split("@")[0].split(":")[0];
  return "***" + base.slice(-4);
}

function getContextInfo(content) {
  for (const part of Object.values(content)) {
    if (part && typeof part === "object" && part.contextInfo) return part.contextInfo;
  }
  return null;
}

const GROUP_STATUS_KEYS = [
  "groupStatusMentionMessage",
  "groupStatusMessage",
  "groupStatusMessageV2",
  "statusMentionMessage",
];

/** What kind of message is this? Used by the backend for sticker and status rules. */
export function detectMessageType(content) {
  if (GROUP_STATUS_KEYS.some((key) => content[key])) return "group_status";
  if (content.stickerMessage) return "sticker";
  if (content.videoMessage?.gifPlayback) return "gif";
  if (content.imageMessage) return "image";
  if (content.videoMessage) return "video";
  if (content.audioMessage) return "audio";
  if (content.documentMessage) return "document";
  if (content.conversation !== undefined || content.extendedTextMessage) return "text";
  return "other";
}

function toNumber(value) {
  if (value === null || value === undefined) return null;
  const n = typeof value === "object" && typeof value.toNumber === "function" ? value.toNumber() : Number(value);
  return Number.isFinite(n) ? n : null;
}

/** The words of a message (or a caption), or null. */
export function extractText(content) {
  return (
    content?.conversation ??
    content?.extendedTextMessage?.text ??
    content?.imageMessage?.caption ??
    content?.videoMessage?.caption ??
    content?.documentMessage?.caption ??
    null
  );
}

// A tap on one of AK's buttons arrives as a reply message. AK's buttons only ever carry a
// command word such as "!more", and a tap is handed to the backend as if the person had
// typed that word. Anything else is ignored.
const BUTTON_COMMAND_RE = /^![a-z]{2,20}$/;

/** The command behind a button tap (new-style quick reply, classic or template button), or null. */
export function extractButtonReply(content) {
  let id = null;
  const native = content?.interactiveResponseMessage?.nativeFlowResponseMessage?.paramsJson;
  if (native) {
    try {
      id = JSON.parse(native)?.id ?? null;
    } catch {
      id = null;
    }
  }
  id ??= content?.buttonsResponseMessage?.selectedButtonId ?? null;
  id ??= content?.templateButtonReplyMessage?.selectedId ?? null;
  return typeof id === "string" && BUTTON_COMMAND_RE.test(id) ? id : null;
}

const MAX_QUOTED_TEXT = 500;
const MAX_TASK_TEXT = 20000; // a GDB written as a message, when an admin replies with !solve

function documentName(content) {
  const name = content?.documentMessage?.fileName ?? content?.documentMessage?.title;
  return name ? String(name).slice(0, 200) : null;
}

function quotedTask(text, context) {
  if (!/^\s*!\s*solve\b/i.test(text ?? "") || !context?.quotedMessage) return {};
  const quoted = normalizeMessageContent(context.quotedMessage);
  const full = quoted ? extractText(quoted) : null;
  return full ? { quoted_full_text: String(full).slice(0, MAX_TASK_TEXT) } : {};
}

/** What the replied-to message was: its ID, its kind and a short piece of its text. */
function describeQuote(context) {
  if (!context?.stanzaId && !context?.quotedMessage) return {};
  const quoted = context.quotedMessage ? normalizeMessageContent(context.quotedMessage) : null;
  const text = quoted ? extractText(quoted) : null;
  return {
    quoted_message_id: context.stanzaId ?? null,
    quoted_type: quoted ? detectMessageType(quoted) : null,
    quoted_text: text ? String(text).slice(0, MAX_QUOTED_TEXT) : null,
    ...(quoted?.documentMessage ? { quoted_filename: documentName(quoted) } : {}),
  };
}

/** Facts about an image, sticker, audio or video (never the file itself). */
export function describeMedia(content) {
  const part = content.imageMessage ?? content.stickerMessage ?? content.audioMessage ?? content.videoMessage;
  if (!part) return {};
  return {
    media_mimetype: part.mimetype ?? null,
    media_size: toNumber(part.fileLength),
    media_seconds: toNumber(part.seconds),
    media_animated: Boolean(part.isAnimated || part.gifPlayback),
    is_voice_note: Boolean(content.audioMessage?.ptt),
  };
}

function toSeconds(ts) {
  if (ts === null || ts === undefined) return null;
  const value = typeof ts === "object" && typeof ts.toNumber === "function" ? ts.toNumber() : Number(ts);
  return Number.isFinite(value) ? value : null;
}

/**
 * Turn a raw Baileys message into the small, plain event the Python backend
 * understands. Returns null for messages AK must never process
 * (own messages, status updates, broadcasts, empty messages).
 */
export function normalizeMessage(msg) {
  if (!msg?.message || !msg?.key?.remoteJid) return null;

  const key = msg.key;
  const chatId = key.remoteJid;

  if (key.fromMe) return null; // loop prevention: never react to our own messages
  if (chatId === "status@broadcast" || chatId.endsWith("@broadcast") || chatId.endsWith("@newsletter")) {
    return null;
  }

  const content = normalizeMessageContent(msg.message); // unwraps ephemeral / view-once wrappers
  if (!content) return null;

  const isGroup = chatId.endsWith("@g.us");

  // Prefer the phone-number ID when WhatsApp gives both a phone ID and a LID.
  const candidates = isGroup
    ? [key.participantAlt, key.participantPn, key.participant]
    : [key.remoteJidAlt, chatId];
  const present = candidates.filter(Boolean);
  const senderId = present[0] ?? null;
  const senderAltId = present.find((value) => value !== senderId) ?? null;

  const text = extractText(content) ?? extractButtonReply(content);

  const context = getContextInfo(content);

  return {
    event_type: "message",
    chat_id: chatId,
    is_group: isGroup,
    provider_message_id: key.id ?? null,
    sender_id: senderId,
    sender_alt_id: senderAltId,
    raw_participant: key.participant ?? null, // needed later to delete a member's message
    message_type: detectMessageType(content),
    text: text || null,
    mentioned_ids: context?.mentionedJid ?? [],
    quoted_sender_id: context?.participant ?? null,
    ...describeQuote(context),
    sender_name: msg.pushName ? String(msg.pushName).slice(0, 100) : null,
    ...describeMedia(content),
    ...(content.documentMessage ? { media_filename: documentName(content) } : {}),
    ...quotedTask(text, context),
    timestamp: toSeconds(msg.messageTimestamp),
  };
}

const PARTICIPANT_EVENTS = {
  add: "member_joined",
  remove: "member_left",
  promote: "member_promoted",
  demote: "member_demoted",
};

/** Turn a Baileys group-participants.update into a plain backend event. */
export function normalizeParticipantsUpdate(update) {
  const eventType = PARTICIPANT_EVENTS[update?.action];
  if (!eventType || !update?.id) return null;
  const participants = (update.participants ?? [])
    .map((p) => (typeof p === "string" ? p : p?.phoneNumber || p?.id))
    .filter(Boolean);
  return {
    event_type: eventType,
    chat_id: update.id,
    is_group: true,
    actor_id: update.authorPn || update.author || null,
    participants,
    action: update.action,
  };
}