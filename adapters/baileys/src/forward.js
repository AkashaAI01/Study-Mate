/**
 * Send one normalized event to the Python backend.
 * Never throws: it returns { ok, status } or { ok: false, error } so one bad
 * request cannot crash the adapter. The shared secret is never logged.
 */
export async function forwardEvent(event, { backendUrl, secret, fetchImpl = fetch, timeoutMs = 5000 }) {
  try {
    const response = await fetchImpl(`${backendUrl}/webhook/adapter/event`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Adapter-Secret": secret,
      },
      body: JSON.stringify(event),
      signal: AbortSignal.timeout(timeoutMs),
    });
    return { ok: response.ok, status: response.status };
  } catch (err) {
    return { ok: false, error: err?.name || "Error" };
  }
}