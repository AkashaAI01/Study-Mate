import { normalizeMessageContent } from "@whiskeysockets/baileys";

/**
 * A small, short-lived memory of RECENT image, sticker, voice-note and document messages.
 * Nothing is downloaded when a message arrives: the backend decides later (after
 * checking who is asking) and then asks for the one file it needs. After the
 * adapter restarts, older media can no longer be fetched.
 */
export const MAX_REMEMBERED = 100;
export const REMEMBER_MS = 60 * 60 * 1000;
const KINDS = ["imageMessage", "stickerMessage", "audioMessage", "documentMessage"];

export function mediaPart(message) {
  const content = normalizeMessageContent(message);
  if (!content) return null;
  for (const kind of KINDS) if (content[kind]) return content[kind];
  return null;
}

export function createMediaStore({ now = Date.now, ttlMs = REMEMBER_MS, max = MAX_REMEMBERED } = {}) {
  const items = new Map();
  const keyOf = (chatId, messageId) => `${chatId}|${messageId}`;

  function prune() {
    const cutoff = now() - ttlMs;
    for (const [key, entry] of items) if (entry.at < cutoff) items.delete(key);
    while (items.size > max) items.delete(items.keys().next().value);
  }

  return {
    remember(msg) {
      if (!msg?.key?.remoteJid || !msg.key.id || !mediaPart(msg.message)) return false;
      items.delete(keyOf(msg.key.remoteJid, msg.key.id));
      items.set(keyOf(msg.key.remoteJid, msg.key.id), { msg, at: now() });
      prune();
      return true;
    },
    get(chatId, messageId) {
      const entry = items.get(keyOf(chatId, messageId));
      if (!entry) return null;
      if (now() - entry.at > ttlMs) {
        items.delete(keyOf(chatId, messageId));
        return null;
      }
      return entry.msg;
    },
    size() {
      prune();
      return items.size;
    },
  };
}

export const mediaStore = createMediaStore();