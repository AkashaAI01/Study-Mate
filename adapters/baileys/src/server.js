import crypto from "node:crypto";
import http from "node:http";

import {
  ActionError,
  addMember,
  deleteMessage,
  downloadMedia,
  getGroupInfo,
  removeMember,
  sendButtons,
  sendDocument,
  sendReaction,
  setGroupMessages,
  sendText,
} from "./actions.js";

const MAX_BODY_BYTES = 1024 * 1024;

/** Remembers the last few message IDs in memory so tests can pick one to delete. */
export function createRecent(limit = 50) {
  const items = [];
  return {
    add(item) {
      items.push(item);
      if (items.length > limit) items.shift();
    },
    list: () => [...items].reverse(),
  };
}

const digest = (value) => crypto.createHash("sha256").update(String(value)).digest();
const secretMatches = (given, expected) => crypto.timingSafeEqual(digest(given ?? ""), digest(expected));

function reply(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

async function readJson(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY_BYTES) throw new ActionError(413, "too_large", "request body too large");
    chunks.push(chunk);
  }
  if (chunks.length === 0) return {};
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw new ActionError(400, "bad_json", "body is not valid JSON");
  }
}

/**
 * The adapter's action API. Listens only on localhost (see index.js),
 * needs the shared secret, and every action except group_info must be
 * switched on in ADAPTER_ALLOW (deny by default).
 */
export function createServer({ secret, allow, getSock, getBotIds = () => [], recent, filesDir, maxFileBytes }) {
  const allowed = new Set(allow);
  const handlers = {
    send_text: (sock, body) => sendText(sock, body),
    send_document: (sock, body) => sendDocument(sock, body, { filesDir, maxBytes: maxFileBytes }),
    send_buttons: (sock, body) => sendButtons(sock, body),
    react: (sock, body) => sendReaction(sock, body),
    delete: (sock, body) => deleteMessage(sock, body),
    remove: (sock, body) => removeMember(sock, body),
    add: (sock, body) => addMember(sock, body),
    group_settings: (sock, body) => setGroupMessages(sock, body),
    download_media: (sock, body) => downloadMedia(sock, body),
    group_info: (sock, body) => getGroupInfo(sock, body),
  };

  return http.createServer(async (req, res) => {
    try {
      if (!secretMatches(req.headers["x-adapter-secret"], secret)) {
        throw new ActionError(401, "unauthorized", "invalid adapter secret");
      }
      const { pathname } = new URL(req.url, "http://localhost");

      if (req.method === "GET" && pathname === "/state") {
        return reply(res, 200, { connected: Boolean(getSock()), allow: [...allowed], bot_ids: getBotIds() });
      }
      if (req.method === "GET" && pathname === "/recent") {
        return reply(res, 200, { items: recent.list() });
      }

      const match = pathname.match(/^\/action\/([a-z_]+)$/);
      if (req.method === "POST" && match) {
        const name = match[1];
        const handler = handlers[name];
        if (!handler) throw new ActionError(404, "not_found", "unknown action");
        if (name !== "group_info" && !allowed.has(name)) {
          throw new ActionError(403, "action_disabled", `${name} is not enabled (see ADAPTER_ALLOW)`);
        }
        const sock = getSock();
        if (!sock) throw new ActionError(503, "not_connected", "WhatsApp is not connected");
        const result = await handler(sock, await readJson(req));
        return reply(res, 200, { ok: true, ...result });
      }
      throw new ActionError(404, "not_found", "unknown route");
    } catch (err) {
      if (err instanceof ActionError) return reply(res, err.status, { ok: false, error: err.code, detail: err.message });
      return reply(res, 502, { ok: false, error: "whatsapp_error", detail: String(err?.message ?? err).slice(0, 200) });
    }
  });
}