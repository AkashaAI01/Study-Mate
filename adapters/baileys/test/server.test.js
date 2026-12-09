import assert from "node:assert/strict";
import test from "node:test";

import { createRecent, createServer } from "../src/server.js";

const SECRET = "s3cret";
const GROUP = "120363000000000000@g.us";

async function withServer(options, run) {
  const sent = [];
  const sock = {
    sendMessage: async (jid, content) => {
      sent.push({ jid, content });
      return { key: { id: "SENT1" } };
    },
  };
  const recent = createRecent(2);
  const server = createServer({
    secret: SECRET,
    allow: ["send_text"],
    getSock: () => (options.connected === false ? null : sock),
    getBotIds: () => ["923496447225@s.whatsapp.net", "777888999@lid"],
    recent,
    filesDir: "/nonexistent",
    maxFileBytes: 10,
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    await run({ base, sent, recent });
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
}

const call = (base, method, path, { secret = SECRET, body } = {}) =>
  fetch(base + path, {
    method,
    headers: { "X-Adapter-Secret": secret, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

test("rejects requests without the right secret", async () => {
  await withServer({}, async ({ base }) => {
    assert.equal((await call(base, "GET", "/state", { secret: "wrong" })).status, 401);
    assert.equal((await fetch(base + "/state")).status, 401);
  });
});

test("an enabled action works", async () => {
  await withServer({}, async ({ base, sent }) => {
    const res = await call(base, "POST", "/action/send_text", { body: { chat_id: GROUP, text: "hi" } });
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { ok: true, message_id: "SENT1" });
    assert.equal(sent.length, 1);
  });
});

test("the existing send_text action carries hidden mentions (no new action to enable)", async () => {
  await withServer({}, async ({ base, sent }) => {
    const everyone = Array.from({ length: 400 }, (_, n) => `${200000 + n}@lid`);
    const res = await call(base, "POST", "/action/send_text", {
      body: { chat_id: GROUP, text: "*IMPORTANT Announcement*\n\nHello", hidden_mentions: everyone },
    });
    assert.equal(res.status, 200);
    assert.equal(sent.length, 1);
    assert.equal(JSON.stringify(sent[0]).includes(everyone[399]), true);
  });
});

test("download_media is refused unless it is listed in ADAPTER_ALLOW", async () => {
  await withServer({}, async ({ base }) => {
    const res = await call(base, "POST", "/action/download_media", { body: { chat_id: GROUP, message_id: "M1", max_bytes: 100 } });
    assert.equal(res.status, 403);
    assert.equal((await res.json()).error, "action_disabled");
  });
});

test("actions not in ADAPTER_ALLOW are refused (deny by default)", async () => {
  await withServer({}, async ({ base, sent }) => {
    const res = await call(base, "POST", "/action/delete", { body: { chat_id: GROUP, message_id: "M1" } });
    assert.equal(res.status, 403);
    assert.equal((await res.json()).error, "action_disabled");
    assert.equal(sent.length, 0);
  });
});

test("returns 503 when WhatsApp is not connected and 400 for bad input", async () => {
  await withServer({ connected: false }, async ({ base }) => {
    assert.equal((await call(base, "POST", "/action/send_text", { body: { chat_id: GROUP, text: "hi" } })).status, 503);
  });
  await withServer({}, async ({ base }) => {
    assert.equal((await call(base, "POST", "/action/send_text", { body: { chat_id: "bad", text: "hi" } })).status, 400);
  });
});

test("state and recent endpoints work; recent keeps only the newest items", async () => {
  await withServer({}, async ({ base, recent }) => {
    recent.add({ message_id: "1" });
    recent.add({ message_id: "2" });
    recent.add({ message_id: "3" });
    assert.deepEqual(await (await call(base, "GET", "/state")).json(), {
      connected: true,
      allow: ["send_text"],
      bot_ids: ["923496447225@s.whatsapp.net", "777888999@lid"],
    });
    assert.deepEqual((await (await call(base, "GET", "/recent")).json()).items.map((i) => i.message_id), ["3", "2"]);
  });
});