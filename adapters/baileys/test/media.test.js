import assert from "node:assert/strict";
import test from "node:test";

import { createMediaStore, mediaPart } from "../src/media.js";

const CHAT = "120363000000000000@g.us";

function mediaMsg(id, kind = "imageMessage", chat = CHAT) {
  return { key: { remoteJid: chat, id, fromMe: false }, message: { [kind]: { mimetype: "x/y", fileLength: 10 } } };
}

test("only images, stickers, voice notes and documents are remembered", () => {
  const store = createMediaStore();
  assert.equal(store.remember(mediaMsg("A", "imageMessage")), true);
  assert.equal(store.remember(mediaMsg("B", "stickerMessage")), true);
  assert.equal(store.remember(mediaMsg("C", "audioMessage")), true);
  assert.equal(store.remember(mediaMsg("D", "videoMessage")), false);
  assert.equal(store.remember(mediaMsg("E", "documentMessage")), true);
  assert.equal(store.remember({ key: { remoteJid: CHAT, id: "F" }, message: { conversation: "hello" } }), false);
  assert.equal(store.remember({ key: {}, message: { imageMessage: {} } }), false);
  assert.equal(store.size(), 4);
});

test("a remembered message is found only in its own chat", () => {
  const store = createMediaStore();
  const msg = mediaMsg("A");
  store.remember(msg);
  assert.equal(store.get(CHAT, "A"), msg);
  assert.equal(store.get("other@g.us", "A"), null);
  assert.equal(store.get(CHAT, "missing"), null);
});

test("media is forgotten after its time is up", () => {
  let now = 1_000_000;
  const store = createMediaStore({ now: () => now, ttlMs: 60_000 });
  store.remember(mediaMsg("A"));
  now += 59_000;
  assert.notEqual(store.get(CHAT, "A"), null);
  now += 2_000;
  assert.equal(store.get(CHAT, "A"), null);
  assert.equal(store.size(), 0);
});

test("only the newest messages are kept when the store is full", () => {
  const store = createMediaStore({ max: 3 });
  for (const id of ["A", "B", "C", "D", "E"]) store.remember(mediaMsg(id));
  assert.equal(store.size(), 3);
  assert.equal(store.get(CHAT, "A"), null);
  assert.notEqual(store.get(CHAT, "E"), null);
});

test("mediaPart finds the media inside wrapped messages", () => {
  assert.deepEqual(mediaPart({ imageMessage: { mimetype: "image/jpeg" } }), { mimetype: "image/jpeg" });
  assert.equal(mediaPart({ conversation: "hi" }), null);
  assert.equal(mediaPart(null), null);
  assert.deepEqual(mediaPart({ ephemeralMessage: { message: { audioMessage: { ptt: true } } } }), { ptt: true });
});