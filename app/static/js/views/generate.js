import { html, attr } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, head, shortHash, stageNav, when } from "./common.js";
import { flow } from "./flow.js";
import { providerList, selectedProvider } from "./providers.js";

const isGenerating = (S, ui) => Boolean(ui.generating || S.inflight);

function picker(S, ui) {
  const current = selectedProvider(S, ui);
  return html`<section class="block"><div class="block-title"><h2>Choose the model</h2></div>
    <div class="providers" role="group" aria-label="Model">${providerList(S).map((p) => html`
      <button class="provider" data-action="pick-provider" data-id="${p.id}" aria-pressed="${p.id === current.id}">
        <b>${p.label}</b><span class="mono small muted">${p.model}</span>
        <span class="chip ${p.ready ? "ok" : "warn"}">${p.ready ? "Ready" : "Needs setup"}</span>
      </button>`)}</div></section>`;
}

function running(S, prov) {
  const since = S.inflight?.started_at ?? "";
  return html`${flow({ active: 1, fast: true })}<section class="block generate-card">
    <div class="block-title"><h2>${S.inflight?.provider ?? prov.label} is working on the specification</h2>${chip("info", "Working")}</div>
    <p class="muted">One request is running. Elapsed <b id="elapsed" data-since="${since}">0s</b>. This can take up to 3 minutes; extra clicks are ignored.</p>
  </section>`;
}

const COPY_BUTTON = (text) => html`<div class="cmd mt-sm"><code>${text}</code>
  <button class="btn btn-sm" data-action="copy" data-text="${text}">${icon("copy", 14)} Copy</button></div>`;

const RESTART = html`Then restart the app (stop it with Ctrl+C and run <code>python -m app.server --open</code>) and reload this page.`;

/** Guidance per provider and per reason it is switched off, so the page says exactly what is missing. */
function connect(S, prov) {
  const hosted = S.server?.hosted;
  let body;
  if (prov.id === "gemini" && !hosted && (prov.code === "tier_unconfirmed" || prov.code === "tier_confirmation_mismatch")) {
    body = html`${callout("warn", prov.code === "tier_unconfirmed" ? "Your key is saved. One more step: confirm the Free Tier" : "The Free Tier confirmation does not match this key",
      html`<p>This app only calls Gemini after you confirm the key's own project has no billing attached, so nothing can be charged.</p>
        <ol class="steps-list"><li>Open <a href="https://aistudio.google.com/projects" target="_blank" rel="noopener">AI Studio, Projects</a> and find the key's project. Its <b>Billing Tier</b> should read <b>Set up billing</b>. Do not click it.</li>
          <li>Run this in a terminal and answer <b>y</b>. It reuses the saved key.</li></ol>`)}
      ${COPY_BUTTON("python -m app.setup")}<p class="muted small mt-sm">${RESTART}</p>`;
  } else if (hosted || prov.code === "paid_model_blocked") {
    body = callout("warn", prov.message, hosted
      ? `Set the key in this host's environment settings, then redeploy or restart it. ${prov.action}`
      : prov.action);
  } else {
    const command = prov.id === "gemini" ? "python -m app.setup" : "python -m app.setup openrouter";
    const where = prov.id === "gemini"
      ? html`No key yet? Create one for free at <a href="https://aistudio.google.com/api-keys" target="_blank" rel="noopener">Google AI Studio</a>.`
      : html`No key yet? Create one at <a href="https://openrouter.ai/keys" target="_blank" rel="noopener">OpenRouter</a>. Only free models are used.`;
    body = html`${callout("warn", `Add your ${prov.label} key`, "Run the one-time setup in a terminal. It asks for your key (hidden), saves it to a local .env file and checks it.")}
      ${COPY_BUTTON(command)}<p class="muted small mt-sm">${RESTART} ${where}</p>`;
  }
  return html`<section class="block"><div class="block-title"><h2>Connect ${prov.label} to generate</h2>${chip("warn", "Not connected")}</div>${body}</section>`;
}

function readyToGenerate(S, prov) {
  const quota = S.server?.live_quota;
  const left = quota?.limit ? html` ${quota.remaining} of ${quota.limit} live generations left this hour on this server.` : "";
  return html`<section class="block generate-card">
    <div class="block-title"><h2>Generate with ${prov.label}</h2>${chip("ok", `${prov.label} ready`)}</div>
    <p class="muted">Sends the documentation sections and your dataset choice to <code>${prov.model}</code>. It makes one request with no automatic retries.
      Only public documentation leaves this machine: no credentials and no customer data.${left}</p>
    <p class="muted small">${prov.tier_note}.</p>
    <button class="btn btn-primary btn-lg" data-action="generate" data-mode="live">${icon("sparkles", 18)} Generate connector</button>
  </section>`;
}

function alternatives(S, prov) {
  const replay = prov.replay;
  return html`<section class="block">
    <div class="block-title"><h2>${prov.ready ? "Other ways to continue" : "No key? Keep exploring"}</h2></div>
    <div class="alt-list">
      <div class="alt"><div class="text"><strong>Replay saved ${prov.label} output</strong>
        <p>${replay ? html`Reuses attempt <code>${replay.attempt_id}</code> from ${when(replay.created_at)}. No model call is made.` : `Available after a live ${prov.label} generation with these exact inputs.`}</p></div>
        <button class="btn btn-sm" data-action="generate" data-mode="replay"${attr("disabled", !replay)}>Replay</button></div>
      <div class="alt"><div class="text"><strong>Use the hand-written example</strong>
        <p>${S.modes.example ? `A specification written by hand for ${S.vendor.display_name}. It is not model output; it exercises the renderer and tests.`
          : `There is no hand-written example for ${S.vendor?.display_name ?? "this vendor"}.`}</p></div>
        <button class="btn btn-sm" data-action="generate" data-mode="example"${attr("disabled", !S.modes.example)}>Use example</button></div>
    </div>
  </section>`;
}

function origin(S) {
  const p = S.generation.provenance;
  if (p.mode === "example") {
    return html`<section class="block">${callout("warn", "Hand-written example loaded", "This is not model output, so it says nothing about how well any model performs.")}</section>`;
  }
  const u = p.usage ?? {};
  const cost = u.cost !== undefined && u.cost !== null ? html`, cost $${u.cost}` : "";
  return html`<section class="block">
    <div class="block-title"><h2>${p.label}</h2>${chip(p.mode === "live" ? "ok" : "warn", p.mode === "live" ? "Fresh call" : "Replayed, no call made")}</div>
    <dl class="kv">
      <dt>Model</dt><dd>${p.model_returned || p.model_requested}</dd>
      <dt>Generated</dt><dd>${when(p.created_at)}, in ${p.elapsed_s} s</dd>
      <dt>Tokens</dt><dd>${u.promptTokenCount ?? "?"} in, ${u.candidatesTokenCount ?? "?"} out, ${u.thoughtsTokenCount ?? 0} thinking${cost}</dd>
      ${p.repair ? html`<dt>Fix</dt><dd>Fix ${p.repair.round} of attempt <span class="mono">${p.repair.of}</span>: ${p.repair.parent_error_count} finding(s) sent, ${p.repair.changes.length} change(s) returned</dd>` : ""}
      <dt>Attempt</dt><dd class="mono">${p.attempt_id}</dd>
      <dt>Output checksum</dt><dd class="mono">${shortHash(p.output_sha256)}…</dd>
    </dl>
  </section>`;
}

function failure(S) {
  const e = S.generation_error;
  return html`<section class="block">${callout("bad", `The last ${e.provider ?? "model"} ${e.kind === "repair" ? "fix request" : "attempt"} failed (${e.code}${e.http_status ? `, HTTP ${e.http_status}` : ""})`,
    html`<p>${e.message}</p><p><b>What to do:</b> ${e.action}</p>
      ${e.attempt_id ? html`<p class="small muted">Attempt ${e.attempt_id} is kept in ${e.artifact}.</p>` : ""}
      ${S.generation ? html`<p class="small muted">The connector shown in the next step is still the earlier one.</p>` : ""}`)}</section>`;
}

export function generateView(S, ui) {
  const busy = isGenerating(S, ui);
  const prov = selectedProvider(S, ui);
  return html`
    ${head("Generate the connector", "An AI model reads the documentation and returns a structured specification: endpoints, fields, authentication, pagination and the evidence for each. It never writes code. A reviewed template turns the specification into the connector.")}
    <div class="sheet">
      ${busy ? "" : picker(S, ui)}
      ${busy ? running(S, prov) : (prov.ready ? readyToGenerate(S, prov) : connect(S, prov))}
      ${S.generation_error && !busy ? failure(S) : ""}
      ${S.generation && !busy ? origin(S) : ""}
      ${busy ? "" : alternatives(S, prov)}
    </div>
    ${stageNav("generate", { label: "Review connector", step: "review", disabled: !S.generation || busy })}`;
}
