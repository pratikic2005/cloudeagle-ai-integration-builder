// Pieces shared by every step view.
import { html, attr, raw } from "../html.js";
import { icon } from "../icons.js";
import { STEPS } from "../steps.js";

export const head = (title, lead) => html`<div class="step-head"><h1>${title}</h1><p>${lead}</p></div>`;

const CALLOUT_ICON = { ok: "check", bad: "alert", warn: "alert", info: "info" };

/** body may be text or html``. */
export const callout = (kind, title, body = "") => html`<div class="callout ${kind}" role="${kind === "bad" ? "alert" : "note"}">
  ${icon(CALLOUT_ICON[kind] ?? "info", 18)}<div class="body"><strong>${title}</strong>${body ? html`<div>${body}</div>` : ""}</div></div>`;

export const chip = (kind, text) => html`<span class="chip ${kind}">${text}</span>`;

/** Clickable evidence references; struck through when the section was removed from the model's input. */
export const evidence = (S, ids) => (ids ?? []).map((id) => {
  const removed = S.excluded.includes(id);
  return html`<button class="ev ${removed ? "removed" : ""}" data-action="evidence" data-id="${id}" data-removed="${removed}"
    title="Show the documentation section">${id}</button>`;
});

/** <details> that remembers whether the visitor opened it across re-renders. */
export const disclosure = (ui, key, summary, body, defaultOpen = false) => html`
  <details class="disclosure" data-key="${key}"${attr("open", ui.open[key] ?? defaultOpen)}>
    <summary>${summary}</summary><div class="inner">${body}</div></details>`;

/** Back / continue footer. `next` = {label, action, step, disabled}. */
export function stageNav(stepId, next) {
  const index = STEPS.findIndex((s) => s.id === stepId);
  const prev = STEPS[index - 1];
  return html`<div class="stage-nav">
    ${prev ? html`<button class="btn btn-quiet" data-action="go" data-step="${prev.id}">${icon("arrowLeft")} ${prev.label}</button>` : html`<span></span>`}
    ${next ? html`<button class="btn btn-primary" ${raw(next.action ? `data-action="${next.action}"` : `data-action="go" data-step="${next.step}"`)}${attr("disabled", next.disabled)}>
      ${next.label} ${icon("arrowRight")}</button>` : ""}</div>`;
}

export const when = (iso) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso ?? "") : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
};
/** "2026-11-16T00:00:00Z" -> "Nov 16, 2026" (UTC, so the window matches what the connector sends). */
export const utcDay = (iso) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso ?? "") : d.toLocaleDateString(undefined, { dateStyle: "medium", timeZone: "UTC" });
};
export const shortHash = (hash, n = 12) => String(hash ?? "").slice(0, n);
