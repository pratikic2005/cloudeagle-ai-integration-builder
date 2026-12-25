import { html, attr } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, disclosure, head, shortHash, stageNav } from "./common.js";
import { currentRun, isStale } from "../steps.js";

const checkRow = (c, i) => html`<li class="${c.passed ? "pass" : "fail"}" style="--i:${i}">${icon(c.passed ? "check" : "x", 16)}<span>${c.label}<small>${c.detail}</small></span></li>`;

function diagnosis(run) {
  const d = run.diagnosis;
  return callout("warn", `What failed: ${d.title}`, html`<p><b>Why:</b> ${d.cause}</p><p><b>How to recover:</b> ${d.action}</p>
    <p>Preview stays blocked until a retest passes.</p>
    ${d.fix === "grant_scopes" ? html`<p><button class="btn btn-primary btn-sm" data-action="fix" data-fix="grant_scopes">Apply fix (simulated): reissue token with all required scopes</button></p>` : ""}
    ${d.fix === "clear_scenario" ? html`<p class="small muted">Once the condition clears, choose “Normal responses” and run the test again.</p>` : ""}`);
}

function datasetTable(run) {
  return html`<table class="table"><thead><tr><th>Dataset</th><th>Status</th><th>Records</th><th>Pages</th></tr></thead><tbody>
    ${Object.entries(run.dataset_results ?? {}).map(([k, d], i) => html`<tr style="--i:${i}"><td class="mono">${k}</td>
      <td>${chip(d.status === "ok" ? "ok" : "bad", d.status)}</td><td><span data-count="${d.record_count}">${d.record_count}</span></td><td><span data-count="${d.pages}">${d.pages}</span></td></tr>
      ${d.error?.message ? html`<tr><td colspan="4" class="small muted">${d.error.message}</td></tr>` : ""}`)}</tbody></table>`;
}

function retryTable(run) {
  if (!run.retries?.length) return "";
  return html`<h3 class="small table-title">Retries</h3><table class="table"><thead><tr><th>Path</th><th>Status</th><th>Attempt</th><th>Wait</th></tr></thead><tbody>
    ${run.retries.map((x) => html`<tr><td><code>${x.path}</code></td><td>${x.status}</td><td>${x.attempt}/3</td><td>${x.wait_s}s</td></tr>`)}</tbody></table>`;
}

function samples(S, ui, run) {
  return Object.entries(run.sample_records ?? {}).filter(([, rows]) => rows.length).map(([key, rows]) =>
    disclosure(ui, `sample-${key}`, `Synthetic sample records: ${key} (${rows.length} shown)`, html`
      <div class="scroll-x"><table class="table"><thead><tr>${Object.keys(rows[0]).map((c) => html`<th>${c}</th>`)}</tr></thead><tbody>
        ${rows.map((r) => html`<tr>${Object.values(r).map((x) => html`<td class="small">${Array.isArray(x) ? x.join(", ") : x}</td>`)}</tr>`)}</tbody></table></div>`, run.passed));
}

function results(S, ui, run) {
  const stale = isStale(S);
  const banner = stale
    ? callout("warn", S.stale_credential_message, `This result belongs to credential revision ${run.credential_revision} (${S.credential_presets[run.credential_preset].label}). The current revision is ${S.credential_revision}, so it is kept as history and does not count toward approval.`)
    : callout(run.passed ? "ok" : "bad", run.passed ? "Test passed" : "Test failed",
      `${run.scenario_label}. ${run.request_count ?? 0} requests, ${(run.retries ?? []).length} retries. Run ${run.run_id} on connector ${shortHash(run.spec_hash)}.`);
  const fresh = ui.animateRun === run.run_id ? "fresh" : "";
  const passedCount = run.checks.filter((c) => c.passed).length;
  return html`<section class="block ${fresh}">${banner}${!stale && run.diagnosis ? diagnosis(run) : ""}</section>
    <section class="block ${fresh}"><div class="split">
      <div><div class="block-title"><h2>Checks</h2><span class="chip plain"><span data-count="${passedCount}">${passedCount}</span>&nbsp;of ${run.checks.length} passed</span></div>
        <ul class="checks">${run.checks.map(checkRow)}</ul></div>
      <div><div class="block-title"><h2>Datasets</h2></div>${datasetTable(run)}${retryTable(run)}</div>
    </div></section>
    ${samples(S, ui, run)}
    ${disclosure(ui, "log", "Connector log (redacted, kept apart from the records)", html`<pre class="log">${(run.logs ?? []).join("\n") || run.crash || "No log output."}</pre>`)}
    <section class="block"><a class="btn" href="/api/download/run.json">${icon("download")} Download run evidence (JSON)</a></section>`;
}

export function testView(S, ui) {
  const can = S.code_available, run = currentRun(S);
  const scenarios = Object.entries(S.scenarios);
  const chosen = S.scenarios[ui.scenario] ?? scenarios[0]?.[1];
  return html`
    ${head("Test on synthetic data", "Runs the actual generated code in an isolated process with the network switched off, against a mock of the vendor's API. Results are compared record by record with known values. No vendor credentials are used.")}
    <div class="sheet">
      <section class="block">
        ${can ? "" : callout("info", "Needs a validated connector", "Resolve the issues in the Review step first.")}
        <div class="split ${can ? "" : "mt-md"}">
          <label class="stack">Simulated token
            <select class="select" data-change="set-credential"${attr("disabled", !can)}>${Object.entries(S.credential_presets).map(([k, v]) => html`<option value="${k}"${attr("selected", S.credential === k)}>${v.label}</option>`)}</select></label>
          <label class="stack">Scenario
            <select class="select" data-bind="scenario"${attr("disabled", !can)}>${scenarios.map(([k, v]) => html`<option value="${k}"${attr("selected", ui.scenario === k)}>${v.label}</option>`)}</select></label>
        </div>
        ${chosen ? html`<p class="muted small mt-sm">${chosen.description}</p>` : ""}
        <div class="row mt-md"><button class="btn btn-primary" data-action="run-test"${attr("disabled", !can)}>${icon("play", 14)} Run test</button>
          ${run ? chip(isStale(S) ? "warn" : (run.passed ? "ok" : "bad"), isStale(S) ? "Retest required" : (run.passed ? "Passed" : "Failed")) : ""}</div>
      </section>
      ${run ? results(S, ui, run) : (S.latest_run ? html`<section class="block">${callout("warn", "Earlier results belong to a previous connector version and no longer count.")}</section>` : "")}
    </div>
    ${stageNav("test", { label: "Approve preview", step: "approve", disabled: !can })}`;
}
