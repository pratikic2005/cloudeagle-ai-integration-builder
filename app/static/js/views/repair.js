// "Fix with <model>": the button panel shown on a blocked connector, and the record of what a fix changed.
import { html, attr } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, disclosure } from "./common.js";
import { flow } from "./flow.js";
import { originLabel } from "./providers.js";

export const isFixing = (S, ui) => Boolean(ui.repairing || S.inflight?.kind === "repair");

export function repairPanel(S, ui) {
  const r = S.repair;
  if (!r?.applicable) return "";
  if (isFixing(S, ui)) {
    return html`<div class="repair running">${flow({ active: 1, fast: true })}
      <p><b>${typeof ui.repairing === "string" ? ui.repairing : (S.inflight?.provider ?? "The model")} is fixing the findings.</b> Elapsed <b id="elapsed" data-since="${S.inflight?.started_at ?? ""}">0s</b>.
        One request is running and can take up to 3 minutes.</p></div>`;
  }
  const failed = S.generation_error?.kind === "repair" ? S.generation_error : null;
  const usable = r.options.filter((o) => o.ready && !r.blocked_reason);
  const primary = usable.find((o) => o.provider === (S.generation.provenance.provider_id ?? "gemini")) ?? usable[0];
  const offline = r.options.filter((o) => !o.ready).map((o) => o.label);
  const note = r.blocked_reason ?? (!usable.length ? `No model is connected, so a live fix is unavailable.${r.options.some((o) => o.replay) ? " A saved fix is available." : ""}` : "");
  return html`<div class="repair">
    <div class="repair-head">${icon("sparkles", 18)}<div><strong>Fix this connector</strong>
      <p>Send the ${r.findings} blocking finding${r.findings === 1 ? "" : "s"} back to a model as one extra request, with the documentation sections that
        contain each missing name. Whatever it returns is validated from scratch, and nothing is approved automatically.</p></div></div>
    ${failed ? callout("bad", `The last fix request failed (${failed.code})`, html`<p>${failed.message}</p><p><b>What to do:</b> ${failed.action}</p>`) : ""}
    <div class="row">
      ${r.options.map((o) => html`<button class="btn ${o === primary ? "btn-primary" : ""}" data-action="repair" data-provider="${o.provider}" data-label="${o.label}"
        title="${o.model}"${attr("disabled", !(o.ready && !r.blocked_reason))}>${icon("sparkles", 16)} Fix with ${o.label}</button>`)}
      ${r.options.filter((o) => o.replay).map((o) => html`<button class="btn" data-action="repair-replay" data-provider="${o.provider}">${icon("refresh", 15)} Replay saved ${o.label} fix</button>`)}
    </div>
    <p class="muted small mt-sm">Fix ${r.round + 1} of ${r.max}. Uses one request, free for the models listed here.${offline.length && usable.length ? ` ${offline.join(" and ")} ${offline.length === 1 ? "is" : "are"} not connected.` : ""}</p>
    ${note ? html`<p class="muted small mt-sm">${note}</p>` : ""}
  </div>`;
}

const chips = (ids, kind) => ids.map((id) => html`<span class="diff-chip ${kind}">${kind === "add" ? "+" : "−"} ${id}</span>`);

export function changeRow(change) {
  let body;
  if (change.kind === "evidence" || change.kind === "list") body = html`${chips(change.added, "add")}${chips(change.removed, "del")}`;
  else if (change.kind === "value") body = html`<code>${change.before}</code><span class="muted">became</span><code>${change.after}</code>`;
  else if (change.kind === "added") body = html`<span class="muted">Added</span><code>${change.after}</code>`;
  else body = html`<span class="muted">Removed</span><code>${change.before}</code>`;
  return html`<li><span class="mono small">${change.path}</span><div class="row">${body}</div></li>`;
}

/** What a fix (live or replayed) changed compared with the specification it was sent. Empty when this is not a fix. */
export function changesPanel(S, ui) {
  const rep = S.generation?.provenance.repair;
  if (!rep) return "";
  const now = S.validation.error_count;
  const verdict = now === 0 ? chip("ok", "Now passes validation") : chip(now < rep.parent_error_count ? "warn" : "bad", `${now} finding${now === 1 ? "" : "s"} remain`);
  const summary = !rep.changes.length
    ? callout("warn", `${originLabel(S.generation.provenance)} changed nothing`, "It returned the same specification, so every finding is still there.")
    : rep.only_evidence_changed
      ? callout("ok", `${rep.changes.length} change${rep.changes.length === 1 ? "" : "s"}, all of them citations`,
        "Every endpoint, field mapping, permission and rule is exactly as it was. Only the documentation references changed.")
      : callout("warn", `${originLabel(S.generation.provenance)} changed more than citations`, "Check each change below before relying on this connector.");
  return html`
    <section class="block">
      <div class="block-title"><h2>What fix ${rep.round} changed</h2>${verdict}</div>
      <p class="block-sub">${rep.parent_error_count} blocking finding${rep.parent_error_count === 1 ? "" : "s"} before, ${now} now.</p>
      ${summary}
      ${rep.changes.length ? html`<ul class="changes">${rep.changes.map(changeRow)}</ul>` : ""}
    </section>
    ${disclosure(ui, "fix-findings", "The findings that were sent to the model", html`<ul class="changes">${rep.findings.map((f) =>
      html`<li><span class="mono small">${f.where}</span><span>${f.message}</span><span class="tag mono">${f.code}</span></li>`)}</ul>`)}`;
}
