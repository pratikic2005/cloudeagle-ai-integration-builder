// Tiny safe-by-default templating. Interpolated values are HTML-escaped unless wrapped with raw()
// or produced by another html`` call, so model output and documentation text can never inject markup.

export class Safe {
  constructor(text) { this.text = text; }
  toString() { return this.text; }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);
export const raw = (text) => new Safe(String(text));

function part(value) {
  if (value instanceof Safe) return value.text;
  if (Array.isArray(value)) return value.map(part).join("");
  if (value === null || value === undefined || value === false) return "";
  return esc(value);
}

export function html(strings, ...values) {
  let out = strings[0];
  values.forEach((value, i) => { out += part(value) + strings[i + 1]; });
  return new Safe(out);
}

/** `checked`, `disabled`, ... as a boolean attribute. */
export const attr = (name, on) => (on ? raw(` ${name}`) : raw(""));
