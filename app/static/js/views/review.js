import { html, raw, esc } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, disclosure, evidence, head, shortHash, stageNav } from "./common.js";
import { isValid } from "../steps.js";
import { changesPanel, repairPanel } from "./repair.js";
import { versionsPanel } from "./versions.js";

// ---- minimal Python highlighter: tokenise the raw text, escape each token, never touch markup
const PY_TOKEN = /(#.*$)|("""[\s\S]*?"""|'''[\s\S]*?''')|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(def|class|return|if|elif|else|for|while|try|except|finally|raise|import|from|as|with|in|not|and|or|is|None|True|False|lambda|yield|pass|break|continue|self|async|await)\b|\b(\d+(?:\.\d+)?)\b/gm;

export function highlightPython(code) {
  let out = "", last = 0;
  for (const m of code.matchAll(PY_TOKEN)) {
    out += esc(code.slice(last, m.index));
    const cls = m[1] ? "c" : (m[2] || m[3]) ? "s" : m[4] ? "k" : "n";
    out += `<span class="tok-${cls}">${esc(m[0])}</span>`;
    last = m.index + m[0].length;
  }
  return raw(out + esc(code.slice(last)));
}

const fieldRow = (S, dataset, f) => html`<tr>
  <td><code>${f.output}</code>${S.catalog[dataset.dataset]?.required_outputs[f.output] ? html` <span class="tag">required</span>` : ""}</td>
  <td class="arrow-cell">${icon("arrowLeft", 14)}</td>
  <td><code>${f.source}</code></td><td>${evidence(S, f.evidence)}</td></tr>`;

const endpoint = (S, d) => html`<article class="endpoint">
  <header><span class="title">${S.catalog[d.dataset]?.label ?? d.dataset}</span><span class="method">${d.method}</span><code>${d.path}</code>
    <span class="scope tag mono">${d.required_scope}</span></header>
  <div class="meta"><div>${d.access_note}</div>
    <div>Query: ${d.query.length ? d.query.map((q) => html`<code>${q.param}=${q.value}</code> ${evidence(S, q.evidence)} `) : "none"}</div>
    ${d.records_field ? html`<div>Records key: <code>${d.records_field}</code></div>` : ""}
    <div>Endpoint evidence: ${evidence(S, d.evidence)}</div></div>
  <div class="scroll-x"><table class="table fields-table"><thead><tr><th>CloudEagle field</th><th><span class="sr-only">is read from</span></th><th>Read from the response at</th><th>Evidence</th></tr></thead>
    <tbody>${d.fields.map((f) => fieldRow(S, d, f))}</tbody></table></div>
</article>`;

function connection(S, spec) {
  const { auth, pagination: pg, rate_limit: rl, context } = spec;
  return html`<section class="block">
    <div class="block-title"><h2>How it connects</h2></div>
    <div class="cols-3">
      <div><h3>Authentication</h3><p><code>${auth.header}: ${auth.token_prefix} &lt;${S.vendor.secret_ref}&gt;</code></p>
        <p class="mt-xs">Permissions to grant: ${auth.required_scopes.map((x) => html`<span class="tag mono">${x}</span> `)}</p>
        <p class="mt-xs">${evidence(S, auth.evidence)}</p></div>
      <div><h3>Pagination</h3><p>${pg.style}: read <code>${pg.next_token_field}</code>, send <code>${pg.token_param}</code>. ${pg.records_field ? html`Records are in <code>${pg.records_field}</code>.` : "Each endpoint names its own records key (shown per dataset)."}</p>
        <p class="mt-xs">${evidence(S, pg.evidence)}</p></div>
      <div><h3>Rate limits</h3><p>On HTTP ${rl.status_code}, wait as told by <code>${rl.retry_after_header}</code>${rl.reset_header ? html`, then <code>${rl.reset_header}</code>` : ""}. At most 3 retries, 60 s waits and 50 pages.</p>
        <p class="mt-xs">${evidence(S, rl.evidence)}</p></div>
    </div>
    ${context.length ? html`<p class="muted small mt-sm">First it looks up context: ${context.map((c) => html`<code>${c.method} ${c.path}</code> for <code>${c.extract}</code> ${evidence(S, c.evidence)} `)}</p>` : ""}
  </section>`;
}

function codeBlock(S, ui) {
  const open = ui.showCode && S.code_available;
  return html`<section class="block">
    <div class="block-title"><h2>Generated Python</h2>${S.code_available ? chip("plain", `${S.code_lines} lines`) : chip("bad", "Not generated")}</div>
    <p class="block-sub">Rendered by a reviewed template from the specification above, so the same specification always gives byte-identical code.</p>
    <div class="row">
      <button class="btn" data-action="toggle-code"${raw(S.code_available ? "" : " disabled")}>${icon("code")} ${open ? "Hide code" : "View code"}</button>
      <a class="btn" href="/api/download/connector.py"${raw(S.code_available ? "" : ' aria-disabled="true" tabindex="-1"')}>${icon("download")} connector.py</a>
      <a class="btn" href="/api/download/spec.json">${icon("download")} Spec and provenance</a>
      <span class="muted small">Version <code>${shortHash(S.spec_hash)}</code></span>
    </div>
    ${S.code_available ? "" : html`<p class="small text-bad mt-sm">No code is rendered from a specification that failed validation.</p>`}
    ${open ? html`<div class="code mt-sm"><pre>${highlightPython(ui.code.text)}</pre></div>` : ""}
  </section>`;
}

function blocked(S, errors) {
  return callout("bad", "Blocked: this connector cannot be approved yet",
    html`<ul class="findings">${errors.map((f) => html`<li><span class="mono small">${f.where}</span><span>${f.message}</span>
      ${f.fix ? html`<em>Fix: ${f.fix}</em>` : ""}<span class="tag mono">${f.code}</span></li>`)}</ul>`);
}

export function reviewView(S, ui) {
  if (!S.generation) {
    return html`${head("Review the connector", "Generate a connector first.")}
      <div class="sheet"><section class="block">${callout("info", "Nothing to review yet", "Generate the connector in the previous step.")}</section></div>
      ${stageNav("review")}`;
  }
  const spec = S.generation.spec, v = S.validation;
  const errors = v.findings.filter((f) => f.severity === "error");
  const warnings = v.findings.filter((f) => f.severity !== "error");

  if (errors.some((f) => f.code === "SCHEMA")) {
    return html`${head("Review the connector", "The output could not be read as a connector specification.")}
      <div class="sheet"><section class="block">${blocked(S, errors)}</section>
        ${disclosure(ui, "raw", "Raw output", html`<div class="code"><pre>${JSON.stringify(spec, null, 1)}</pre></div>`)}
        ${versionsPanel(S, ui)}</div>
      ${stageNav("review")}`;
  }

  const fieldCount = spec.datasets.reduce((n, d) => n + d.fields.length, 0);
  return html`
    ${head("Review the connector", "This is what CloudEagle would call, with the documentation evidence for each choice. Click any blue reference to read the exact section it cites.")}
    <div class="sheet">
      <section class="block">
        <div class="block-title"><h2>${isValid(S) ? "Passed every check" : "Blocked"}</h2>${isValid(S) ? chip("ok", "Validated") : chip("bad", `${v.error_count} issue(s)`)}</div>
        ${isValid(S)
          ? callout("ok", `${spec.datasets.length} read-only endpoint(s), ${fieldCount} mapped fields`, "Every endpoint, parameter and field is backed by a cited documentation section and allowed by policy (approved GET endpoints only, sensitive fields denied).")
          : blocked(S, errors)}
        ${repairPanel(S, ui)}
        ${warnings.length ? callout("warn", "Notes", html`<ul>${warnings.map((f) => html`<li>${f.code} ${f.where}: ${f.message}</li>`)}</ul>`) : ""}
        ${spec.unresolved.length ? callout(spec.unresolved.some((u) => u.blocking) ? "bad" : "warn", "The documentation did not cover everything",
          html`<ul>${spec.unresolved.map((u) => html`<li>${u.blocking ? html`<b>Blocking:</b> ` : ""}${u.requirement}: ${u.reason}</li>`)}</ul>`) : ""}
      </section>
      ${changesPanel(S, ui)}
      <section class="block"><div class="block-title"><h2>What it calls</h2></div>${spec.datasets.map((d) => endpoint(S, d))}</section>
      ${connection(S, spec)}
      ${spec.assumptions.length ? html`<section class="block"><div class="block-title"><h2>Assumptions the model made</h2></div>
        <ul class="muted plain-list">${spec.assumptions.map((a) => html`<li>${a}</li>`)}</ul></section>` : ""}
      ${codeBlock(S, ui)}
      ${versionsPanel(S, ui)}
    </div>
    ${stageNav("review", { label: "Test the connector", step: "test", disabled: !S.code_available })}`;
}
