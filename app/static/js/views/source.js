import { html } from "../html.js";
import { icon } from "../icons.js";
import { callout, chip, disclosure, head, shortHash, stageNav, when } from "./common.js";
import { flow } from "./flow.js";

/** Which configured vendor accepts this URL's host. Same rule as the server: https and an exact host match. */
export function detectVendor(url, vendors) {
  try {
    const u = new URL(url);
    if (u.protocol !== "https:") return null;
    return (vendors ?? []).find((v) => v.allowed_doc_hosts.includes(u.hostname.toLowerCase())) ?? null;
  } catch {
    return null;
  }
}

function vendorCard(v, detected) {
  const isDetected = detected?.vendor === v.vendor;
  return html`<button type="button" class="vendor-card${v.ready ? "" : " experimental"}${isDetected ? " detected" : ""}"
      data-action="pick-vendor" data-url="${v.supplied_source}"${v.ready ? "" : " disabled"} aria-pressed="${isDetected ? "true" : "false"}">
    <span class="vendor-name">${v.display_name}</span>
    <span class="vendor-status">${v.ready ? chip("ok", "Ready") : chip("warn", "Not set up yet")}</span>
    ${v.datasets?.length ? html`<span class="vendor-hosts small muted">Collects: ${v.datasets.join(", ")}</span>` : ""}
    <span class="vendor-hosts small muted">${v.allowed_doc_hosts.join(", ")}</span>
    ${isDetected ? html`<span class="detected-badge">${icon("check", 12)} Detected</span>` : ""}
  </button>`;
}

function vendorPicker(S, ui) {
  const vendors = S.vendors ?? [];
  if (!vendors.length) return "";
  const detected = detectVendor(ui.url, vendors);
  const ready = vendors.filter((v) => v.ready);
  const pending = vendors.filter((v) => !v.ready);
  return html`<section class="block">
    <div class="block-title"><h2>Supported vendors</h2></div>
    <p class="block-sub">Pick one to fill in its documentation link, or paste a link from one of these sites.</p>
    <div class="vendor-grid">${ready.map((v) => vendorCard(v, detected))}</div>
    ${pending.length ? html`<details class="mt-md">
      <summary class="muted small">Configured but not set up yet (${pending.length})</summary>
      <div class="vendor-grid">${pending.map((v) => vendorCard(v, detected))}</div>
      <ul class="small muted mt-sm">${pending.map((v) => html`<li><b>${v.display_name}</b>: ${v.missing.join("; ")}</li>`)}</ul>
    </details>` : ""}
  </section>`;
}

function loaded(S, ui) {
  const s = S.source;
  const changed = (s.drift ?? []).filter((p) => p.status !== "unchanged").length;
  const refreshed = s.mode === "live";
  return html`
    <section class="block">
      <div class="block-title"><h2>${S.vendor.display_name} documentation</h2>${chip("ok", "Loaded")}</div>
      ${refreshed
        ? (changed
          ? callout("warn", `${changed} of ${s.pages.length} pages differ from the saved copy`, "The official docs changed since the copy was captured. Review the generated connector carefully.")
          : callout("ok", "Refreshed from the official site", `All ${s.pages.length} pages match the saved copy.`))
        : callout("info", "Using the saved copy", `Captured ${when(s.retrieved_at)}. Use “Refresh from official site” to fetch the pages again.`)}
      <dl class="kv mt-md">
        <dt>Pages</dt><dd>${s.pages.length} official pages from ${new URL(s.pages[0].url).host}</dd>
        <dt>Evidence sections</dt><dd>${s.chunk_count}, each one citable by the connector</dd>
        <dt>Method</dt><dd>${s.method}</dd>
      </dl>
    </section>
    ${disclosure(ui, "pages", "View the pages and their checksums", html`
      <div class="scroll-x"><table class="table"><thead><tr><th>Page</th><th>URL</th><th>SHA-256</th>${s.drift ? html`<th>Vs. saved</th>` : ""}</tr></thead><tbody>
        ${s.pages.map((p, i) => html`<tr><td class="mono">${p.key}</td><td class="small">${p.url}</td><td class="mono">${shortHash(p.sha256)}…</td>
          ${s.drift ? html`<td>${chip(s.drift[i].status === "unchanged" ? "ok" : "warn", s.drift[i].status)}</td>` : ""}</tr>`)}
      </tbody></table></div>`)}`;
}

export function sourceView(S, ui) {
  const detected = detectVendor(ui.url, S.vendors);
  const hosts = (S.vendors ?? []).filter((v) => v.ready).flatMap((v) => v.allowed_doc_hosts).join(", ");
  const detectedInfo = !ui.url ? "" : detected
    ? html`<span class="detected-info">${icon(detected.ready ? "check" : "alert", 14)} ${detected.ready ? html`Detected <strong>${detected.display_name}</strong>` : html`<strong>${detected.display_name}</strong> is configured but not set up yet`}</span>`
    : html`<span class="hint text-bad">This link is not from a supported documentation site.</span>`;

  return html`
    ${head("Choose the API documentation", "Paste the vendor's official API docs link. The builder reads a curated set of its pages and cites them as evidence for everything it generates.")}
    <div class="sheet">
      ${flow()}
      <section class="block">
        <label class="stack" for="url">Documentation URL
          <span class="field">${icon("globe")}<input id="url" type="text" inputmode="url" spellcheck="false" autocomplete="off" value="${ui.url}" data-bind="url" placeholder="https://developer.example.com/api/docs"></span>
          ${detectedInfo}
          <span class="hint muted">Supported documentation sites: ${hosts || "loading…"}. Any page on a supported site loads the same curated set of pages; nothing is crawled.</span>
        </label>
        <div class="row mt-md">
          <button class="btn btn-primary" data-action="load-docs" data-mode="captured">${icon("file")} Load documentation</button>
          <button class="btn" data-action="load-docs" data-mode="live">${icon("refresh")} Refresh from official site</button>
        </div>
      </section>
      ${vendorPicker(S, ui)}
      ${S.source ? loaded(S, ui) : ""}
    </div>
    ${stageNav("docs", { label: "Choose data", step: "data", disabled: !S.source })}`;
}
