// Entry point: renders the shell and the current step, and routes every click to a named action.
import { api, refreshQuietly, store, subscribe } from "./store.js";
import { answerConfirm, closeDialog, confirmDialog, notify, showEvidence } from "./overlays.js";
import { nextStep, stepStates } from "./steps.js";
import { toggleTheme } from "./theme.js";
import { selectedProvider } from "./views/providers.js";
import { gate, rail, topbar } from "./views/shell.js";
import { detectVendor, sourceView } from "./views/source.js";
import { dataView } from "./views/data.js";
import { generateView } from "./views/generate.js";
import { reviewView } from "./views/review.js";
import { testView } from "./views/test.js";
import { approveView } from "./views/approve.js";

const VIEWS = { docs: sourceView, data: dataView, generate: generateView, review: reviewView, test: testView, approve: approveView };
const $ = (id) => document.getElementById(id);
const { ui } = store;
const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const JUST_DONE_MS = 900;

/** Replace an element's content only when it actually changed, so untouched regions never restart their animations. */
function paint(el, markup) {
  if (el._markup === markup.text) return;
  el._markup = markup.text;
  el.innerHTML = markup.text;
}

/** Remember which steps completed since the last render so the rail can celebrate them once. */
function trackCompletions(states) {
  const now = Date.now();
  ui.justDone ??= new Map();
  for (const [id, st] of Object.entries(states)) {
    if (ui.prevStates && st.state === "done" && ui.prevStates[id]?.state !== "done") ui.justDone.set(id, now + JUST_DONE_MS);
  }
  ui.prevStates = states;
  for (const [id, until] of ui.justDone) if (until < now) ui.justDone.delete(id);
}

function render() {
  const S = store.S;
  if (!S) return;
  const states = stepStates(S);
  if (!ui.step || !states[ui.step]?.available) ui.step = nextStep(S);
  trackCompletions(states);
  const view = { ...ui, justDone: { has: (id) => ui.justDone.has(id) } };
  // A repaint can replace the field being typed in; put focus and the caret back so typing is never interrupted.
  const active = document.activeElement;
  const typing = active?.id && active.matches("input[type=url], input[type=text], input[type=search]")
    ? { id: active.id, start: active.selectionStart, end: active.selectionEnd } : null;

  paint($("topbar"), topbar(S, view));
  paint($("rail"), rail(S, view));
  const stepChanged = ui.step !== ui.shownStep;
  ui.shownStep = ui.step;
  $("view").classList.toggle("view-enter", stepChanged);
  paint($("view"), VIEWS[ui.step](S, ui));
  paint($("gate"), gate(S, ui));
  const field = typing && document.getElementById(typing.id);
  if (field && document.activeElement !== field) {
    field.focus({ preventScroll: true });
    try { field.setSelectionRange(typing.start, typing.end); } catch { /* type=url has no selection API in some browsers */ }
  }
  animateCounts();
  watchGeneration();
}

function go(step) {
  ui.step = step;
  render();
  window.scrollTo({ top: 0 });
  $("view").focus({ preventScroll: true });
}

// ---- motion helpers
function animateCounts() {
  if (prefersReducedMotion()) return;
  document.querySelectorAll(".fresh [data-count]").forEach((el) => {
    const end = Number(el.dataset.count), start = performance.now();
    const tick = (now) => {
      const p = Math.min(1, (now - start) / 750);
      el.textContent = Math.round(end * (1 - (1 - p) ** 3));
      if (p < 1) requestAnimationFrame(tick);
    };
    el.textContent = "0";
    requestAnimationFrame(tick);
    setTimeout(() => { el.textContent = String(end); }, 1000);  // browsers may pause animation frames; the real number must always show
  });
}

function confetti(rect) {
  if (prefersReducedMotion()) return;
  const colors = ["#3d5cf5", "#14b8a6", "#f6c04f", "#ff6b5f", "#7d93ff", "#4fdc9c"];
  const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
  for (let i = 0; i < 34; i++) {
    const piece = document.createElement("span");
    const angle = Math.random() * Math.PI * 2, distance = 90 + Math.random() * 190;
    piece.className = "confetti";
    piece.style.cssText = `left:${x}px;top:${y}px;--c:${colors[i % colors.length]};--dx:${Math.cos(angle) * distance}px;`
      + `--dy:${Math.sin(angle) * distance - 70}px;--rot:${Math.random() * 720 - 360}deg`;
    document.body.append(piece);
    setTimeout(() => piece.remove(), 1600);
  }
}

// ---- live generation: keep the elapsed timer moving and notice when a reloaded page's job finishes
let poller = null;
function watchGeneration() {
  if (!store.S.inflight || poller) return;
  poller = setInterval(async () => {
    const S = await refreshQuietly();
    if (!S.inflight && !ui.generating) { clearInterval(poller); poller = null; render(); }
  }, 2000);
}
setInterval(() => {
  const el = $("elapsed");
  const since = Date.parse(el?.dataset.since) || ui.generating;
  if (el && since) el.textContent = `${Math.max(0, Math.round((Date.now() - since) / 1000))}s`;
}, 1000);

/** One "Fix with <model>" request (live) or a saved fix (replay). The page stays on the Review step. */
async function runRepair(mode, provider, label) {
  if (ui.generating || store.S.inflight) return;
  if (mode === "repair") { ui.generating = Date.now(); ui.repairing = label; render(); }
  const { ok } = await api("/api/generate", { mode, provider });
  ui.generating = null; ui.repairing = null; ui.showCode = false;
  if (ok) {
    const v = store.S.validation;
    notify(v.status === "valid" ? "Fixed: the connector now passes validation." : `Fix returned, but ${v.error_count} blocking issue(s) remain.`);
  }
  render();
}

// ---- actions (button data-action="name")
const readChecked = (name) => [...document.querySelectorAll(`input[name=${name}]:checked`)].map((x) => x.value);
const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

const ACTIONS = {
  go: (el) => go(el.dataset.step),
  theme: (el) => toggleTheme(el),

  "load-docs": async (el) => {
    const { ok } = await api("/api/source", { url: ui.url, mode: el.dataset.mode });
    if (ok) notify(el.dataset.mode === "live" ? "Documentation refreshed from the official site." : "Documentation loaded.");
  },

  "save-data": async () => {
    const datasets = readChecked("ds"), excluded = readChecked("ex");
    const S = store.S;
    if (!sameSet(datasets, S.datasets) || !sameSet(excluded, S.excluded)) {
      const { ok } = await api("/api/inputs", { datasets, excluded });
      if (!ok) return;
    }
    go("generate");
  },

  "set-excluded": async (el) => {
    const excluded = el.dataset.ids ? el.dataset.ids.split(",") : [];
    const datasets = readChecked("ds");
    const { ok } = await api("/api/inputs", { datasets: datasets.length ? datasets : store.S.datasets, excluded });
    if (ok) notify(excluded.length ? "Documentation hidden. Generate again to see the safeguard react." : "All documentation restored.");
  },

  generate: async (el) => {
    if (ui.generating || store.S.inflight) return;
    const mode = el.dataset.mode;
    if (mode === "live") { ui.generating = Date.now(); render(); }
    const { ok } = await api("/api/generate", { mode, provider: selectedProvider(store.S, ui).id });
    ui.generating = null;
    ui.showCode = false;
    if (ok) go("review"); else render();
  },

  "toggle-code": async () => {
    ui.showCode = !ui.showCode;
    if (ui.showCode && ui.code.hash !== store.S.spec_hash) {
      ui.code = { hash: store.S.spec_hash, text: await (await fetch("/api/connector.py")).text() };
    }
    render();
  },

  "run-test": async () => {
    const { ok } = await api("/api/test", { scenario: ui.scenario });
    if (!ok || !store.S.latest_run) return;
    ui.animateRun = store.S.latest_run.run_id;   // reveal this result once
    render();
    ui.animateRun = null;
  },

  fix: (el) => api("/api/fix", { fix: el.dataset.fix }),
  repair: (el) => runRepair("repair", el.dataset.provider, el.dataset.label),
  "repair-replay": (el) => runRepair("repair_replay", el.dataset.provider),
  "pick-vendor": (el) => { ui.url = el.dataset.url; render(); document.getElementById("url")?.focus(); },
  "pick-provider": (el) => { ui.provider = el.dataset.id; if (el.dataset.go) go(el.dataset.go); else render(); },

  approve: async (el) => {
    const rect = el.getBoundingClientRect();
    const { ok } = await api("/api/approve", {});
    if (!ok) return;
    ui.celebrate = true;
    render();
    confetti(rect);
    notify("Approved for a simulated read-only preview.");
    setTimeout(() => { ui.celebrate = false; }, 3500);
  },

  reset: async () => {
    const yes = await confirmDialog({ title: "Start over?", text: "This clears the loaded documentation, the connector, test results and approval for this session.", confirmLabel: "Start over" });
    if (!yes) return;
    ui.step = null; ui.showCode = false; ui.celebrate = false;
    await api("/api/reset", {});
    go("docs");
  },

  "version-compare": async (el) => {
    const { ok, data } = await api(`/api/versions/diff?a=${encodeURIComponent(el.dataset.a)}&b=${encodeURIComponent(el.dataset.b)}`);
    if (ok) { ui.versionDiff = data; render(); }
  },
  "version-close-diff": () => { ui.versionDiff = null; render(); },
  "version-restore": async (el) => {
    const yes = await confirmDialog({ title: `Restore v${el.dataset.n}?`,
      text: "It comes back as a new version and is validated again. Test results and approval never carry over, so you will need to test it before approving.",
      confirmLabel: "Restore" });
    if (!yes) return;
    ui.versionDiff = null; ui.showCode = false;
    const { ok } = await api("/api/versions/restore", { version: Number(el.dataset.n) });
    if (ok) notify(`v${el.dataset.n} restored as a new version. Test it before approving.`);
  },
  evidence: (el) => showEvidence(el.dataset.id, el.dataset.removed === "true"),
  copy: async (el) => { await navigator.clipboard?.writeText(el.dataset.text); notify("Copied to clipboard."); },
  "close-dialog": (el) => closeDialog(el.dataset.target),
  "confirm-yes": () => answerConfirm(true),
  "confirm-no": () => answerConfirm(false),
};

document.addEventListener("click", async (event) => {
  const el = event.target.closest("[data-action]");
  const action = el && ACTIONS[el.dataset.action];
  if (!action || el.disabled) return;
  el.classList.add("is-busy");
  try { await action(el); } finally { el.classList?.remove("is-busy"); }
});

// Selects that act on change, inputs that remember their value, <details> that remember being open.
document.addEventListener("change", (event) => {
  const el = event.target;
  if (el.dataset.change === "set-credential") api("/api/credential", { preset: el.value });
  else if (el.dataset.bind) { ui[el.dataset.bind] = el.value; if (el.dataset.bind === "scenario") render(); }
});

document.addEventListener("input", (event) => {
  const el = event.target;
  if (el.dataset.bind === "url") {
    const before = detectVendor(ui.url, store.S?.vendors)?.vendor ?? null;
    ui.url = el.value;
    const after = detectVendor(ui.url, store.S?.vendors)?.vendor ?? null;
    if (before !== after || !ui.url) render(); // only when the "Detected" hint changes, so typing stays smooth
  }
  if (el.matches("[data-filter]")) filterPicker(el.value.trim().toLowerCase());
});

/** Live-filter the documentation sections in the safeguard lab without re-rendering (so ticked boxes are kept). */
function filterPicker(query) {
  document.querySelectorAll(".mini-check").forEach((label) => { label.hidden = Boolean(query) && !label.dataset.filterText.toLowerCase().includes(query); });
  document.querySelectorAll(".picker-cols").forEach((group) => {
    group.previousElementSibling.hidden = ![...group.children].some((label) => !label.hidden);
  });
}

document.addEventListener("toggle", (event) => { if (event.target.dataset?.key) ui.open[event.target.dataset.key] = event.target.open; }, true);
$("confirm").addEventListener("cancel", () => answerConfirm(false));

subscribe(render);

api("/api/state");
