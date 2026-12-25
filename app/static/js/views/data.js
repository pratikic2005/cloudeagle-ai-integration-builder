import { html, attr } from "../html.js";
import { icon } from "../icons.js";
import { callout, disclosure, head, stageNav, utcDay } from "./common.js";

/* Vendor specifics (icons, page titles, one-click lab presets, scope wording) come from the vendor profile via S.vendor_ui. */

const option = (S, key, dataset) => html`
  <label class="option">
    <input type="checkbox" name="ds" value="${key}"${attr("checked", S.datasets.includes(key))}>
    <span class="check-box">${icon("check", 14)}</span>
    <span class="grow">
      <span class="o-title">${icon(dataset.icon ?? "file", 16)} ${dataset.label}</span>
      <span class="o-desc">${dataset.admin_description}</span>
      <span class="fields">${Object.keys(dataset.required_outputs).map((f) => html`<span class="tag mono">${f}</span>`)}</span>
    </span>
  </label>`;

function pickerGroups(S) {
  const pages = [...new Set(S.removable_evidence.map((e) => e.id.split("#")[0]))];
  return pages.map((page) => html`<h4>${S.vendor_ui.page_titles[page] ?? page}</h4>
    <div class="picker-cols">${S.removable_evidence.filter((e) => e.id.startsWith(`${page}#`)).map((e) => html`
      <label class="mini-check" data-filter-text="${e.id}"><input type="checkbox" name="ex" value="${e.id}"${attr("checked", S.excluded.includes(e.id))}>
        <span class="check-box">${icon("x", 10)}</span><span class="mono" title="${e.heading}">${e.id.split("#")[1]}</span></label>`)}</div>`);
}

function lab(S) {
  const hidden = S.excluded.length;
  return html`<div class="lab">
    <p class="muted small">This is an optional test tool, not part of normal use. Every box below is one section of the vendor's documentation.
      Hiding a section withholds it from the model, as if the vendor's docs were incomplete, so you can watch the builder refuse a connector
      whose fields it can no longer back with evidence. Leave everything unticked for a real run.</p>
    <div class="presets">${S.vendor_ui.lab_presets.map((p) => html`<button class="preset" data-action="set-excluded" data-ids="${p.ids.join(",")}"${attr("disabled", !S.source)}>
      <b>${p.title}</b><span>${p.text}</span></button>`)}</div>
    <div class="row">
      ${hidden ? html`<span class="chip warn">${hidden} section${hidden === 1 ? "" : "s"} hidden</span>
        <button class="btn btn-sm" data-action="set-excluded" data-ids="">${icon("refresh", 14)} Restore all documentation</button>` : html`<span class="chip plain">All documentation visible</span>`}
    </div>
    <div class="picker"><label class="field">${icon("search", 15)}<input type="search" placeholder="Filter ${S.removable_evidence.length} sections" data-filter aria-label="Filter documentation sections"></label>
      <div class="picker-list">${pickerGroups(S)}</div></div>
  </div>`;
}

export function dataView(S, ui) {
  const w = S.window;
  const windowed = S.datasets.some((key) => S.catalog[key]?.windowed);
  return html`
    ${head("Pick what to collect", "Choose the datasets CloudEagle needs from this vendor. Each one is mapped to a documented, read-only endpoint.")}
    <div class="sheet">
      <section class="block">${Object.entries(S.catalog).map(([key, dataset]) => option(S, key, dataset))}</section>
      <section class="block">
        ${callout("info", "Scope of the data",
          html`${S.vendor_ui.scope_note}${w && windowed ? html` Events counted: those that <b>start</b> from ${utcDay(w.start)} up to ${utcDay(w.end)} (UTC).` : ""}
            Changing this selection clears any connector, test results and approval.`)}
      </section>
      ${disclosure(ui, "advanced", html`${icon("flask", 15)} Advanced: test the safeguards (optional)`, lab(S), S.excluded.length > 0)}
    </div>
    ${stageNav("data", { label: "Save and continue", action: "save-data" })}`;
}
