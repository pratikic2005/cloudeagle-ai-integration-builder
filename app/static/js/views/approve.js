import { html, attr } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, head, shortHash, stageNav, when } from "./common.js";
import { currentRun, isStale, isValid } from "../steps.js";

const PATH = [
  { title: "Validate the specification", text: "Schema, read-only policy and documentation evidence." },
  { title: "Test with a mock API", text: "Synthetic data, no network. The prototype stops here." },
  { title: "Test against the vendor's test account", text: "Real API with a separate test organization or token, where the vendor offers one." },
  { title: "Read-only preview in production", text: "Approved by an admin and bounded by pages, rate and fields." },
  { title: "Scheduled sync", text: "With monitoring, alerts and a pause switch." },
];

function ladder(S) {
  const done = [isValid(S), S.eligibility.eligible || Boolean(S.approval), false, false, false];
  const here = done.findIndex((d) => !d);
  return html`<ol class="ladder">${PATH.map((p, i) => html`<li class="${done[i] ? "done" : (i === here ? "here" : "future")}">
    <span class="dot">${done[i] ? icon("check", 14) : ""}</span><div><strong>${p.title}</strong><p>${p.text}</p></div></li>`)}</ol>`;
}

export function approveView(S) {
  const el = S.eligibility, ap = S.approval, run = currentRun(S);
  return html`
    ${head("Approve a read-only preview", "A connector can be approved only if its specification is valid and the latest test, on this exact version and the current credential, passed every required check. The server enforces this rule, not the page.")}
    <div class="sheet">
      <section class="block">
        <div class="block-title"><h2>Eligibility</h2>${ap ? chip("ok", "Approved (simulated)") : (el.eligible ? chip("ok", "Eligible") : chip("bad", "Blocked"))}</div>
        ${ap
          ? callout("ok", `Approved ${ap.approved_by?.name ? `by ${ap.approved_by.name}, ` : ""}${when(ap.approved_at)}`, `Connector ${shortHash(ap.spec_hash)}, run ${ap.run_id}, credential revision ${ap.credential_revision}, from ${ap.origin.label}. A change to the connector or credential, or a later failed test, revokes this.`)
          : el.eligible
            ? callout("ok", "Eligible for a simulated read-only preview", `Evidence: run ${el.latest_run_id} on connector ${shortHash(el.spec_hash)}.`)
            : callout("bad", "Not eligible yet", html`<ul>${el.reasons.map((r) => html`<li>${r}</li>`)}</ul>`)}
        ${run ? html`<p class="muted small mt-sm">Mock-test evidence: run ${run.run_id} ${run.passed ? "passed" : "failed"}, ${run.checks.filter((c) => c.passed).length} of ${run.checks.length} checks${isStale(S) ? ". Out of date: credentials changed." : "."}</p>` : ""}
        <div class="row mt-md">
          <button class="btn btn-primary" data-action="approve"${attr("disabled", !el.eligible || Boolean(ap))}>${icon("shield", 16)} Approve preview</button>
          ${el.eligible ? "" : html`<button class="btn btn-quiet" data-action="approve">Try anyway and see the server refuse</button>`}
        </div>
        <p class="muted small mt-sm">Approval is a simulation: nothing is deployed and no ${S.vendor?.display_name ?? "vendor"} account is contacted.</p>
      </section>
      <section class="block">
        <div class="block-title"><h2>Path to production</h2></div>
        <p class="block-sub">Customers aren't asked to act as developers, so each stage adds evidence before the connector touches more real data.</p>
        ${ladder(S)}
      </section>
    </div>
    ${stageNav("approve")}`;
}
