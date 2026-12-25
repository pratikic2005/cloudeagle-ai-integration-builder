import { html, attr, raw } from "../html.js";
import { icon } from "../icons.js";
import { STEPS, currentRun, isStale, isValid, stepStates } from "../steps.js";

const BRAND_MARK = raw(`<svg class="brand-mark" viewBox="0 0 32 32" aria-hidden="true"><rect class="bg" width="32" height="32" rx="8"/>
  <path class="path" pathLength="1" d="M9 21.5h5.2a3 3 0 0 0 3-3v-5a3 3 0 0 1 3-3H23" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>
  <circle class="dot" cx="9" cy="21.5" r="2.6" fill="#fff"/><circle class="dot" cx="23" cy="10.5" r="2.6" fill="#fff"/></svg>`);

export function topbar(S) {
  return html`
    <div class="brand">${BRAND_MARK}<span>Integration Builder <small class="hide-sm">for CloudEagle</small></span></div>
    <span class="chip plain info hide-sm">Prototype</span>
    <span class="spacer"></span>
    ${S.modes.providers.map((p) => html`<button class="chip ${p.ready ? "ok" : "warn"}" data-action="pick-provider" data-id="${p.id}" data-go="generate"
      title="${p.ready ? `${p.model}: live generation is available` : p.message}">${p.label} ${p.ready ? "ready" : "not connected"}</button>`)}
    <button class="btn btn-quiet btn-sm" data-action="reset">${icon("refresh", 14)} <span class="hide-sm">Start over</span></button>
    ${S.server?.auth === "auth0" && S.server.user ? html`<a class="btn btn-quiet btn-sm" href="/logout" title="Signed in as ${S.server.user.name}${S.server.user.email && S.server.user.email !== S.server.user.name ? ` (${S.server.user.email})` : ""}">${icon("logout", 14)} <span class="hide-sm">Sign out</span></a>` : ""}
    <button class="icon-btn" data-action="theme" aria-label="Switch between light and dark mode" title="Light / dark">${icon("moon", 17, "icon-moon")}${icon("sun", 17, "icon-sun")}</button>`;
}

export function rail(S, ui) {
  const states = stepStates(S);
  const furthest = STEPS.reduce((n, s, i) => (states[s.id].state === "done" ? i : n), -1);
  const fraction = Math.max(0, furthest) / (STEPS.length - 1);
  return html`
    <div class="rail-title"><strong>${S.vendor ? `${S.vendor.display_name} connector` : "New connector"}</strong>
      <span>${S.vendor ? S.vendor_ui.tagline : "Start with the API docs"}</span></div>
    <ol class="steps" style="--fraction:${fraction}">
      <li class="progress-line" aria-hidden="true" style="height:calc((100% - 36px) * ${fraction})"></li>
      ${STEPS.map((step, i) => {
        const st = states[step.id];
        const mark = st.state === "done" ? icon("check", 16) : st.state === "bad" ? icon("x", 16) : st.state === "warn" ? icon("refresh", 14) : i + 1;
        return html`<li><button class="step-item ${st.state} ${ui.step === step.id ? "current" : ""} ${ui.justDone?.has(step.id) ? "just-done" : ""}" data-action="go" data-step="${step.id}"
          ${ui.step === step.id ? html`aria-current="step"` : ""}${attr("disabled", !st.available)}>
          <span class="step-node">${mark}</span>
          <span class="step-text"><span class="step-label">${step.label}</span><span class="step-note">${st.note}</span></span></button></li>`;
      })}
    </ol>`;
}

function checklist(S) {
  const run = currentRun(S);
  const valid = isValid(S);
  const item = (state, title, note) => html`<li class="${state}"><span class="icon">${state === "pass" ? icon("check", 12) : state === "fail" ? icon("x", 12) : state === "stale" ? icon("refresh", 11) : ""}</span>
    <span><strong>${title}</strong><small>${note}</small></span></li>`;
  return html`<ul class="gate-list">
    ${item(S.source ? "pass" : "", "Documentation loaded", S.source ? `${S.source.chunk_count} citable sections` : "Not loaded yet")}
    ${item(!S.generation ? "" : valid ? "pass" : "fail", "Specification validated",
      !S.generation ? "No connector generated yet" : valid ? "Evidence, schema and read-only policy" : `${S.validation.error_count} blocking issue(s)`)}
    ${item(!run ? "" : isStale(S) ? "stale" : run.passed ? "pass" : "fail", "Tested on this version",
      !run ? "Not tested yet" : isStale(S) ? "Credentials changed: retest" : run.passed ? `Run ${run.run_id}` : "Latest run failed")}
    ${item(S.approval ? "pass" : "", "Preview approved", S.approval ? "Approved (simulated)" : "Needs every check above")}
  </ul>`;
}

function verdict(S, ui) {
  if (S.approval) return html`<div class="gate-status ok ${ui?.celebrate ? "celebrate" : ""}"><strong>${icon("shield", 16)} Approved for preview</strong><p>Any change to the connector or credential, or a later failed test, revokes this.</p></div>`;
  if (S.eligibility.eligible) return html`<div class="gate-status ok"><strong>${icon("check", 16)} Ready to approve</strong><p>The latest test passed on this exact connector.</p></div>`;
  if (!S.generation) return html`<div class="gate-status"><strong>Nothing to release yet</strong><p>Load documentation, then generate a connector.</p></div>`;
  const run = currentRun(S);
  const failed = run && !isStale(S) && !run.passed ? run.checks.filter((c) => c.required && !c.passed).length : 0;
  const reason = failed ? `The latest test failed ${failed} required check${failed === 1 ? "" : "s"}. Fix the cause and test again.` : S.eligibility.reasons[0];
  return html`<div class="gate-status bad"><strong>${icon("lock", 16)} Preview blocked</strong><p>${reason}</p></div>`;
}

const RULES = [
  "Read-only: only approved GET endpoints are allowed",
  "Every field must cite a documentation section",
  "The model writes a specification, never code",
  "Tests run offline in an isolated process on synthetic data",
  "Secrets are referenced by name and redacted from logs",
  "The server refuses approval after a failed or outdated test",
];

export function gate(S, ui) {
  const events = S.events.slice(-6).reverse();
  return html`
    <h2>Release checks</h2>${verdict(S, ui)}${checklist(S)}
    <h2>Safeguards in force</h2>
    <ul class="rules">${RULES.map((r) => html`<li>${icon("shield", 14)}<span>${r}</span></li>`)}</ul>
    <h2>Activity</h2>
    ${events.length ? html`<ul class="activity">${events.map((e) => html`<li><time>${e.at.slice(11, 19)} UTC</time>${e.text}</li>`)}</ul>` : html`<p class="muted small">Nothing yet.</p>`}`;
}
