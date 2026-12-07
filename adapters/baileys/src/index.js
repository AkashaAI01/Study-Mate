import { readdir, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import makeWASocket, {
  DisconnectReason,
  fetchLatestWaWebVersion,
  jidNormalizedUser,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";
import P from "pino";

import { forwardEvent } from "./forward.js";
import { maskId, normalizeMessage, normalizeParticipantsUpdate } from "./normalize.js";
import { createRecent, createServer } from "./server.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BOT_NUMBER = (process.env.BOT_NUMBER || "").replace(/\D/g, "");
const SECRET = process.env.ADAPTER_SHARED_SECRET || "";
const BACKEND_URL = (process.env.BACKEND_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const PORT = Number(process.env.ADAPTER_PORT || 3001);
const ALLOW = (process.env.ADAPTER_ALLOW || "send_text,send_document")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);
const AUTH_DIR = path.join(HERE, "..", "auth");
const FILES_DIR = path.resolve(HERE, "..", "..", "..", "storage", "uploads");
const MAX_FILE_BYTES = 20 * 1024 * 1024;

// Optional diagnostics (both off by default): ADAPTER_DEBUG=1 prints one line for every
// WhatsApp message that arrives (never its text); ADAPTER_LOG_LEVEL=warn shows Baileys errors.
const DEBUG = process.env.ADAPTER_DEBUG === "1";
const LOG_LEVEL = process.env.ADAPTER_LOG_LEVEL || "silent";

const RECONNECT_DELAY_MS = 5000;
const MAX_PAIRING_ATTEMPTS = 5; // each try = one fresh pairing code
let pairingActive = false; // a pairing code was issued and the phone has not linked yet
let pairingAttempts = 0;

// Empty the auth folder but keep the folder itself (it may be a mounted disk).
async function clearAuthFolder() {
  const names = await readdir(AUTH_DIR).catch(() => []);
  await Promise.all(names.map((name) => rm(path.join(AUTH_DIR, name), { recursive: true, force: true })));
}
const DEDUPE_WINDOW_MS = 5 * 60 * 1000;

function fail(message) {
  console.error(`[adapter] ${message}`);
  process.exit(1);
}

if (!BOT_NUMBER) fail("BOT_NUMBER is missing in the .env file (digits only, with country code).");
if (!SECRET) fail("ADAPTER_SHARED_SECRET is missing in the .env file.");

process.on("unhandledRejection", (err) => {
  console.error("[adapter] unhandled error:", err?.message || err);
});

let currentSock = null;
let connected = false;
const recent = createRecent();
const seen = new Map(); // simple duplicate guard; the backend adds a database-level one on Day 3

function isDuplicate(chatId, messageId) {
  const now = Date.now();
  for (const [k, t] of seen) if (now - t > DEDUPE_WINDOW_MS) seen.delete(k);
  const id = `${chatId}:${messageId}`;
  if (seen.has(id)) return true;
  seen.set(id, now);
  return false;
}

// Action API for the Python backend: localhost only, shared secret, deny-by-default.
const server = createServer({
  secret: SECRET,
  allow: ALLOW,
  getSock: () => (connected ? currentSock : null),
  getBotIds: () =>
    [currentSock?.user?.id, currentSock?.user?.lid].filter(Boolean).map((id) => jidNormalizedUser(id)),
  recent,
  filesDir: FILES_DIR,
  maxFileBytes: MAX_FILE_BYTES,
});
server.on("error", (err) => fail(`action server error: ${err.code || err.message} (is port ${PORT} already in use?)`));
server.listen(PORT, "127.0.0.1", () => {
  console.log(`[adapter] action API on 127.0.0.1:${PORT}; enabled actions: ${ALLOW.join(", ") || "none"}`);
});

async function requestPairing(sock) {
  try {
    const code = await sock.requestPairingCode(BOT_NUMBER);
    pairingActive = true;
    pairingAttempts += 1;
    const formatted = code.match(/.{1,4}/g)?.join("-") || code;
    console.log(`\n[adapter] PAIRING CODE for ${maskId(BOT_NUMBER)}:  ${formatted}`);
    console.log("[adapter] On that phone: WhatsApp > Linked devices > Link with phone number, then type the code.\n");
  } catch (err) {
    console.error("[adapter] could not get a pairing code:", err?.message || err);
  }
}

async function forwardAndLog(event, label) {
  const result = await forwardEvent(event, { backendUrl: BACKEND_URL, secret: SECRET });
  console.log(`[adapter] ${label} -> backend ${result.ok ? "OK" : `FAILED (${result.status ?? result.error})`}`);
}

async function start() {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH_DIR);
  const { version } = await fetchLatestWaWebVersion();

  console.log(
    `[adapter] using live WhatsApp Web version: ${version.join(".")}`
  );

  const sock = makeWASocket({
    version,
    auth: state,
    logger: P({ level: LOG_LEVEL }),
    printQRInTerminal: false,
  });
  currentSock = sock;

  sock.ev.on("creds.update", saveCreds);

  if (!state.creds?.me?.id) {
    setTimeout(() => requestPairing(sock), 3000);
  }

  sock.ev.on("connection.update", ({ connection, lastDisconnect }) => {
    if (connection === "open") {
      connected = true;
      pairingActive = false;
      pairingAttempts = 0;
      console.log(`[adapter] ONLINE as ${maskId(sock.user?.id)}; sending events to ${BACKEND_URL}`);
    }
    if (connection === "close") {
      connected = false;
      const code = lastDisconnect?.error?.output?.statusCode;
      const reason = lastDisconnect?.error?.message ?? "no message";
      console.log(`[adapter] connection closed (code ${code ?? "unknown"}): ${reason}`);
      if (code === DisconnectReason.restartRequired) pairingActive = false; // 515: the phone linked, WhatsApp only wants a restart
      if (pairingActive && (code === DisconnectReason.timedOut || code === DisconnectReason.loggedOut)) {
        // A pairing code was issued but nobody used it in time. The half-made login in the
        // auth folder can never work, so remove it and ask for a brand-new code.
        pairingActive = false;
        if (pairingAttempts >= MAX_PAIRING_ATTEMPTS) {
          console.log(`[adapter] the pairing code was not used after ${pairingAttempts} tries. Restart the app to try again.`);
          return;
        }
        console.log(`[adapter] pairing code not used in time (try ${pairingAttempts}/${MAX_PAIRING_ATTEMPTS}); creating a new one...`);
        clearAuthFolder()
          .then(() => setTimeout(() => start().catch((err) => console.error("[adapter] restart failed:", err?.message || err)), RECONNECT_DELAY_MS))
          .catch((err) => console.error("[adapter] could not reset the auth folder:", err?.message || err));
        return;
      }
      if (code === DisconnectReason.loggedOut) {
        console.log("[adapter] logged out. Delete adapters/baileys/auth and start again to re-pair.");
        return;
      }
      console.log(`[adapter] reconnecting in ${RECONNECT_DELAY_MS / 1000}s...`);
      setTimeout(() => start().catch((err) => console.error("[adapter] restart failed:", err?.message || err)), RECONNECT_DELAY_MS);
    }
  });

  sock.ev.on("messages.upsert", async ({ messages, type }) => {
    if (DEBUG) {
      for (const msg of messages) {
        console.log(
          `[adapter:debug] upsert type=${type} fromMe=${Boolean(msg.key?.fromMe)} ` +
            `chat=${maskId(msg.key?.remoteJid)} hasContent=${Boolean(msg.message)} ` +
            `stub=${msg.messageStubType ?? "none"}`
        );
      }
    }
    if (type !== "notify") return;
    for (const msg of messages) {
      const event = normalizeMessage(msg);
      if (!event) continue;
      if (isDuplicate(event.chat_id, event.provider_message_id)) continue;

      recent.add({
        chat_id: event.chat_id,
        message_id: event.provider_message_id,
        participant: event.raw_participant,
        sender_id: event.sender_id,
        timestamp: event.timestamp,
      });
      await forwardAndLog(event, `message group=${event.is_group} chat=${maskId(event.chat_id)} sender=${maskId(event.sender_id)}`);
    }
  });

  sock.ev.on("group-participants.update", async (update) => {
    const event = normalizeParticipantsUpdate(update);
    if (!event) return;
    await forwardAndLog(event, `${event.event_type} chat=${maskId(event.chat_id)} people=${event.participants.length}`);
  });
}

start().catch((err) => fail(`could not start: ${err?.message || err}`));