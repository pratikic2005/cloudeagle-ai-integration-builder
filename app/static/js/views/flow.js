// The product in one picture: docs -> AI model -> template -> tests. Used on the first step and while generating.
import { html } from "../html.js";
import { icon } from "../icons.js";

const NODES = [
  { icon: "file", title: "Official docs", note: "cited as evidence" },
  { icon: "sparkles", title: "AI model", note: "writes a spec, not code" },
  { icon: "layers", title: "Template", note: "renders the client" },
  { icon: "flask", title: "Mock test", note: "synthetic data" },
];

/** `active` highlights one node (the one currently working); nodes before it show as done. `fast` speeds up the flow. */
export function flow({ active = -1, fast = false } = {}) {
  return html`<div class="flow ${fast ? "fast" : ""}" aria-hidden="true">${NODES.map((n, i) => html`
    ${i ? html`<span class="flow-link"><i style="--d:${(i * 0.45).toFixed(2)}s"></i></span>` : ""}
    <div class="flow-node ${i === active ? "active" : (active > i ? "done" : "")}" style="--i:${i}">
      <span class="flow-icon">${icon(n.icon, 20)}</span><b>${n.title}</b><small>${n.note}</small></div>`)}</div>`;
}
