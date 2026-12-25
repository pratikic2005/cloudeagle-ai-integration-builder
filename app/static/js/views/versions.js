// Connector versions: every generation for this documentation and dataset selection, compare two, restore one.
import { html } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, shortHash, when } from "./common.js";
import { changeRow } from "./repair.js";

const APPROVAL = {
  approved: ["ok", "Approved"],
  cancelled: ["plain", "Approval cancelled"],
  revoked: ["warn", "Approval revoked"],
};

function testsText(runs) {
  if (!runs.length) return "Not tested";
  const passed = runs.filter((r) => r.passed).length;
  return `${runs.length} test run${runs.length === 1 ? "" : "s"}, latest ${runs[runs.length - 1].passed ? "passed" : "failed"}${passed && passed < runs.length ? ` (${passed} passed)` : ""}`;
}

function versionRow(v, current) {
  const [kind, text] = v.approval ? APPROVAL[v.approval.status] : [null, null];
  return html`<li class="version${v.current ? " is-current" : ""}">
    <div class="version-main">
      <span class="version-n">v${v.n}</span>
      <div><div class="version-label">${v.label}</div>
        <div class="muted small">${when(v.created_at)} · <code>${shortHash(v.spec_hash)}</code> · ${testsText(v.runs)}</div>
        ${v.approval?.approved_by?.name ? html`<div class="muted small">Approved by ${v.approval.approved_by.name}${v.approval.approved_at ? `, ${when(v.approval.approved_at)}` : ""}.</div>` : ""}
        ${v.approval?.reason ? html`<div class="muted small">${text}: ${v.approval.reason}.</div>` : ""}</div>
    </div>
    <div class="row version-side">
      ${v.validation_status === "valid" ? chip("ok", "Validated") : chip("bad", `Blocked, ${v.error_count} issue${v.error_count === 1 ? "" : "s"}`)}
      ${kind ? chip(kind, text) : ""}
      ${v.current ? chip("plain", "Current") : html`
        <button class="btn btn-sm" data-action="version-compare" data-a="${v.n}" data-b="${current.n}">${icon("code", 14)} Compare with v${current.n}</button>
        ${v.spec_hash === current.spec_hash ? chip("plain", "Same as current")
          : html`<button class="btn btn-sm" data-action="version-restore" data-n="${v.n}">${icon("refresh", 14)} Restore</button>`}`}
    </div>
  </li>`;
}

function codeDiff(lines) {
  return html`<div class="code mt-sm"><pre>${lines.map((line) => {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "meta" : line.startsWith("@@") ? "hunk"
      : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
    return html`<span class="diff-line ${cls}">${line}\n</span>`;
  })}</pre></div>`;
}

function diffPanel(d) {
  const codeNote = !d.code_available.a || !d.code_available.b
    ? html`<p class="muted small">v${d.code_available.a ? d.b : d.a} failed validation, so it has no generated code to compare.</p>` : "";
  return html`<div class="version-diff">
    <div class="block-title"><h3>What changed from v${d.a} to v${d.b}</h3>
      <button class="btn btn-sm" data-action="version-close-diff">Close</button></div>
    ${!d.spec_changes.length ? callout("info", "The specifications are identical", "Both versions describe exactly the same connector.")
      : html`<ul class="changes">${d.spec_changes.map(changeRow)}</ul>`}
    <h3 class="mt-sm">Generated code</h3>
    ${codeNote}
    ${d.code_diff.length ? codeDiff(d.code_diff) : (d.code_available.a && d.code_available.b ? html`<p class="muted small">The code is identical.</p>` : "")}
    ${d.code_diff_truncated ? html`<p class="muted small">Only the first part of the code difference is shown.</p>` : ""}
  </div>`;
}

export function versionsPanel(S, ui) {
  const versions = S.versions ?? [];
  if (!versions.length) return "";
  const current = versions.find((v) => v.current) ?? versions[0];
  return html`<section class="block">
    <div class="block-title"><h2>Versions</h2>${chip("plain", `${versions.length} kept`)}</div>
    <p class="block-sub">Each generation, fix or restore is a new version. A new version never inherits test results or approval, so restoring an
      older one means testing it again before it can be approved.</p>
    <ol class="versions">${versions.map((v) => versionRow(v, current))}</ol>
    ${ui.versionDiff && [ui.versionDiff.a, ui.versionDiff.b].every((n) => versions.some((v) => v.n === n)) ? diffPanel(ui.versionDiff) : ""}
  </section>`;
}
