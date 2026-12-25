// Client state and the only place that talks to the server.
import { notify } from "./overlays.js";

export const store = {
  S: null,            // latest server state (GET /api/state)
  ui: {               // view-only state that never leaves the browser
    step: null,
    url: "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer",
    provider: null,   // which model the visitor picked; null = first one that is ready
    scenario: "success",
    showCode: false,
    code: { hash: null, text: "" },
    generating: null, // Date.now() while a live generation started from this tab is running
    open: {},         // <details> open/closed memory, keyed by data-key
  },
};

let onChange = () => {};
export const subscribe = (fn) => { onChange = fn; };

/** GET when `body` is undefined, otherwise POST JSON. Resolves with {ok, data}; never throws. */
export async function api(path, body) {
  let res, data;
  try {
    res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    data = await res.json().catch(() => ({ error: `Unexpected response (HTTP ${res.status})` }));
  } catch {
    notify("Could not reach the server. Check that it is still running.", "bad");
    return { ok: false, data: {} };
  }
  if (res.status === 401 && data.signin) { // the Auth0 sign-in expired: back to the sign-in page
    location.assign(data.signin);
    return { ok: false, data: {} };
  }
  if (data.state) store.S = data.state;
  else if (path === "/api/state" && res.ok) store.S = data;
  if (!res.ok) notify(data.error || `Request failed (HTTP ${res.status})`, "bad");
  onChange();
  return { ok: res.ok, data };
}

/** Replace state without re-rendering (used by the generation poller). */
export async function refreshQuietly() {
  try {
    const res = await fetch("/api/state");
    if (res.ok) store.S = await res.json();
  } catch { /* the next poll will try again */ }
  return store.S;
}
