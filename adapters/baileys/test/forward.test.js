import assert from "node:assert/strict";
import test from "node:test";

import { forwardEvent } from "../src/forward.js";

const opts = { backendUrl: "http://backend.test", secret: "s3cret" };

test("sends the secret header and JSON body to the webhook", async () => {
  let captured;
  const fakeFetch = async (url, init) => {
    captured = { url, init };
    return { ok: true, status: 200 };
  };
  const result = await forwardEvent({ event_type: "message", chat_id: "x@g.us" }, { ...opts, fetchImpl: fakeFetch });
  assert.deepEqual(result, { ok: true, status: 200 });
  assert.equal(captured.url, "http://backend.test/webhook/adapter/event");
  assert.equal(captured.init.headers["X-Adapter-Secret"], "s3cret");
  assert.equal(JSON.parse(captured.init.body).chat_id, "x@g.us");
});

test("a rejected request returns ok false with the status", async () => {
  const fakeFetch = async () => ({ ok: false, status: 401 });
  assert.deepEqual(await forwardEvent({}, { ...opts, fetchImpl: fakeFetch }), { ok: false, status: 401 });
});

test("a network error never throws", async () => {
  const fakeFetch = async () => {
    throw new TypeError("fetch failed");
  };
  const result = await forwardEvent({}, { ...opts, fetchImpl: fakeFetch });
  assert.equal(result.ok, false);
  assert.equal(result.error, "TypeError");
});