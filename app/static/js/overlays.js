// Toasts and dialogs (evidence viewer, confirmation). DOM only; no application state.
import { html } from "./html.js";
import { icon } from "./icons.js";

const $ = (id) => document.getElementById(id);

export function notify(message, kind = "info") {
  const el = document.createElement("div");
  el.className = `toast ${kind === "bad" ? "bad" : ""}`;
  el.innerHTML = html`${icon(kind === "bad" ? "alert" : "check")}<span></span>`.text;
  el.querySelector("span").textContent = message;
  $("toasts").append(el);
  setTimeout(() => el.remove(), kind === "bad" ? 9000 : 3500);
}

export async function showEvidence(id, removed) {
  let chunk;
  try { chunk = await (await fetch(`/api/evidence?id=${encodeURIComponent(id)}`)).json(); } catch { chunk = {}; }
  $("evidence-title").textContent = id;
  $("evidence-source").textContent = chunk.url
    ? `${chunk.url}${removed ? "  (removed from what the model receives)" : ""}`
    : "This section is not in the loaded documentation.";
  $("evidence-body").textContent = chunk.text || chunk.error || "";
  $("evidence").showModal();
}

let pending = null;

export function confirmDialog({ title, text, confirmLabel = "Confirm" }) {
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  $("confirm-yes").textContent = confirmLabel;
  $("confirm").showModal();
  return new Promise((resolve) => { pending = resolve; });
}

export function answerConfirm(yes) {
  $("confirm").close();
  pending?.(yes);
  pending = null;
}

export const closeDialog = (id) => $(id).close();
