"""Spec validation: schema → policy → evidence. Runs before anything is rendered.

Generic rules; vendor policy (approved endpoints, denied fields/params, base URL) comes from the vendor profile.
A citation is "supporting" only if the cited chunk was in the evidence pack the model was given AND its text
literally contains the claimed name (endpoint line, `param`, `field`, header). That proves the docs mention the
thing in the cited place; semantic correctness is still reviewed by a human before approval.
"""
from __future__ import annotations

import re

from .catalog import (context_tokens, datasets_for, endpoint_documented, endpoint_needle, name_needles,
                      per_dataset_records, records_field)
from .spec import check_schema, spec_schema

PATH_RE = re.compile(r"^/[a-z0-9_\-/.]+$")  # dots allow RPC-style paths such as /users.list; '..' is refused below
WINDOW_VALUES = ("{window_start}", "{window_end}")
SEG_RE = re.compile(r"^[a-z_][a-z0-9_]*(\[\])?$")
LITERAL_RE = re.compile(r"^[A-Za-z0-9_:.\-]{1,64}$")
MAX_FIELDS = 20
MAX_QUERY = 8


def _f(severity, code, where, message, fix="", **extra):
    """A finding. Evidence findings also carry `needle` (the text the docs must contain) and `cited` (the chunks that were
    cited), which lets a repair request name the chunks that do contain it."""
    return {"severity": severity, "code": code, "where": where, "message": message, "fix": fix, **extra}


def validate_spec(spec: dict, *, profile: dict, requested: list[str], pack: list[dict]) -> dict:
    findings: list[dict] = []
    schema_errs = check_schema(spec, spec_schema(profile))
    if schema_errs:
        findings += [_f("error", "SCHEMA", e.split(":")[0], e, "Regenerate; the model output did not match the spec schema.")
                     for e in schema_errs[:20]]
        return _report(findings, spec)

    chunks = {c["id"]: c["text"] for c in pack}
    base = profile["api_base_url"]

    def cited_text(ids: list[str], where: str) -> str:
        if not ids:
            findings.append(_f("error", "NO_EVIDENCE", where, "No evidence cited.",
                               "Every endpoint, parameter and field must cite documentation."))
        missing = [i for i in ids if i not in chunks]
        if missing:
            findings.append(_f("error", "EVIDENCE_NOT_PROVIDED", where,
                               f"Cites evidence that was not in the documentation provided: {', '.join(missing)}",
                               "Restore the documentation section or mark the requirement unresolved."))
        return "\n".join(chunks[i] for i in ids if i in chunks)

    def supports(text: str, needle: str) -> bool:
        return needle.lower() in text.lower()

    def names(text: str, name: str) -> bool:
        """A field, parameter or key name counts as documented in one of the forms the vendor profile allows."""
        return any(supports(text, n) for n in name_needles(profile, name))

    def name_finding(where: str, message: str, name: str, cited: list[str], fix: str = "") -> dict:
        needles = name_needles(profile, name)
        return _f("error", "UNSUPPORTED_CLAIM", where, message, fix, needle=needles[0], needles=needles, cited=cited)

    catalog_all = datasets_for(profile)
    tokens = context_tokens(profile)

    # ---- base URL / auth / pagination / rate limits
    if spec["base_url"].rstrip("/") != base:
        findings.append(_f("error", "BASE_URL", "base_url", f"{spec['base_url']} is not the approved API host {base}."))
    a = spec["auth"]
    atext = cited_text(a["evidence"], "auth")
    if a["scheme"] != "bearer":
        findings.append(_f("error", "AUTH_UNSUPPORTED", "auth", "Only bearer-token auth has a reviewed template."))
    elif not supports(atext, "bearer"):
        findings.append(_f("error", "UNSUPPORTED_CLAIM", "auth", "Cited evidence does not mention bearer authentication.",
                           needle="bearer", cited=a["evidence"]))
    if a["header"] != "Authorization" or a["token_prefix"] != "Bearer":
        findings.append(_f("error", "AUTH_HEADER", "auth", "Expected 'Authorization: Bearer <token>'."))

    p = spec["pagination"]
    ptext = cited_text(p["evidence"], "pagination")
    if p["style"] == "page_token":
        for name in (p["token_param"], (p["next_token_field"] or "").split(".")[-1]):
            if not name or not names(ptext, name):
                findings.append(name_finding("pagination", f"Pagination name '{name}' is not in the cited evidence.", name or "", p["evidence"]))
    contract = profile.get("pagination")  # reviewed paging contract: what the vendor's responses actually look like
    if contract and p["style"] == "page_token":
        for key in ("token_param", "next_token_field"):
            if p[key] != contract[key]:
                findings.append(_f("error", "PAGINATION_MISMATCH", f"pagination.{key}",
                                   f"The specification says {key} is {p[key]!r}, but the reviewed {profile['display_name']} paging contract "
                                   f"is {contract[key]!r}. A wrong path makes the connector stop after the first page.",
                                   "Use the documented response path, including any parent object."))
    elif contract and p["style"] == "none":
        findings.append(_f("error", "PAGINATION_MISMATCH", "pagination.style",
                           f"{profile['display_name']} list endpoints are paginated; a connector without paging would miss records."))
    if not per_dataset_records(profile) and (not p["records_field"] or not SEG_RE.match(p["records_field"])):
        findings.append(_f("error", "PAGINATION", "pagination.records_field", "Invalid records field."))

    r = spec["rate_limit"]
    rtext = cited_text(r["evidence"], "rate_limit")
    if r["status_code"] != 429:
        findings.append(_f("warning", "RATE_LIMIT", "rate_limit", "Rate-limit status is not 429; retry handling uses 429 and 5xx."))
    for h in (r["reset_header"], r["retry_after_header"]):
        if h and not supports(rtext, h):
            findings.append(_f("error", "UNSUPPORTED_CLAIM", "rate_limit", f"Header '{h}' is not in the cited evidence.",
                               needle=h, cited=r["evidence"]))

    # ---- context steps
    produced = set()
    needed: dict[str, list[str]] = {}  # scope -> where it is needed (context steps and datasets)
    for i, c in enumerate(spec["context"]):
        where = f"context[{i}]"
        ctext = cited_text(c["evidence"], where)
        _check_endpoint(findings, profile, c["method"], c["path"], ctext, base, where, c["evidence"])
        for seg in c["extract"].split("."):
            if not SEG_RE.match(seg) or not names(ctext, seg):
                findings.append(name_finding(where, f"Extract path segment '{seg}' is not in the cited evidence.", seg, c["evidence"]))
        if c["required_scope"] and not (supports(ctext, c["required_scope"]) or supports(atext, c["required_scope"])):
            findings.append(_f("error", "UNSUPPORTED_CLAIM", where, f"Scope '{c['required_scope']}' is not in the cited evidence.",
                               needle=c["required_scope"], cited=c["evidence"] + a["evidence"]))
        produced.add("{" + c["name"] + "}")
        _check_scope(findings, profile, c, where, needed)

    # ---- datasets
    unresolved = spec["unresolved"]
    covered = {d["dataset"] for d in spec["datasets"]}
    for name in requested:
        if name not in covered and not any(u["dataset"] == name and u["blocking"] for u in unresolved):
            findings.append(_f("error", "DATASET_MISSING", name, f"Requested dataset '{name}' is neither generated nor reported unresolved."))
    for i, d in enumerate(spec["datasets"]):
        where = f"datasets[{i}] ({d['dataset']})"
        if d["dataset"] not in requested:
            findings.append(_f("error", "NOT_REQUESTED", where, "Spec includes a dataset the admin did not request.",
                               "Remove it; connectors retrieve only what was asked for."))
            continue
        dtext = cited_text(d["evidence"], where)
        _check_endpoint(findings, profile, d["method"], d["path"], dtext, base, where, d["evidence"])
        if d["required_scope"] and not (supports(dtext, d["required_scope"]) or supports(atext, d["required_scope"])):
            findings.append(_f("error", "UNSUPPORTED_CLAIM", where, f"Scope '{d['required_scope']}' is not in the cited evidence.",
                               needle=d["required_scope"], cited=d["evidence"] + a["evidence"]))
        _check_scope(findings, profile, d, where, needed)
        if per_dataset_records(profile):
            rf = records_field(spec, d)
            if not rf or not SEG_RE.match(rf):
                findings.append(_f("error", "PAGINATION", f"{where}.records_field", "Invalid records field."))
            elif not names(dtext, rf):
                findings.append(name_finding(where, f"Records key '{rf}' is not in the cited evidence.", rf, d["evidence"]))
        if len(d["query"]) > MAX_QUERY:
            findings.append(_f("error", "POLICY", where, "Too many query parameters."))
        for q in d["query"]:
            qtext = cited_text(q["evidence"], f"{where}.query.{q['param']}") + "\n" + dtext
            if q["param"] in profile.get("denied_query_params", []):
                findings.append(_f("error", "POLICY_DENIED_PARAM", where, f"Query parameter '{q['param']}' is not allowed by policy."))
            if not names(qtext, q["param"]):
                findings.append(name_finding(where, f"Query parameter '{q['param']}' is not in the cited evidence.", q["param"],
                                             q["evidence"] + d["evidence"]))
            v = q["value"]
            if v.startswith("{"):
                if v not in tokens:
                    findings.append(_f("error", "POLICY", where, f"Unknown context token {v}."))
                elif v not in WINDOW_VALUES and v not in produced:
                    findings.append(_f("error", "CONTEXT_MISSING", where, f"Uses {v} but no context step produces it."))
            elif not LITERAL_RE.match(v):
                findings.append(_f("error", "POLICY", where, f"Query literal {v!r} is not a simple value."))
        catalog = catalog_all[d["dataset"]]
        values = [q["value"] for q in d["query"]]
        if catalog.get("windowed") and ("{window_start}" not in values or "{window_end}" not in values):
            findings.append(_f("error", "WINDOW", where, "Usage data must be bounded by the requested time window."))
        for token, why in catalog.get("require_tokens", {}).items():  # reviewed rule: e.g. results must cover the whole organization
            if token not in values:
                findings.append(_f("error", "SCOPE_OF_RECORDS", where, why))

        allowed_outputs = {**catalog["required_outputs"], **catalog["optional_outputs"]}
        mapped = set()
        if len(d["fields"]) > MAX_FIELDS:
            findings.append(_f("error", "POLICY", where, "Too many fields."))
        for fld in d["fields"]:
            fw = f"{where}.{fld['output']}"
            if fld["output"] not in allowed_outputs:
                findings.append(_f("error", "UNKNOWN_OUTPUT", fw, f"'{fld['output']}' is not a catalog output for {d['dataset']}."))
                continue
            ftext = cited_text(fld["evidence"], fw)
            endpoint_docs = {e.split("#")[0] for e in d["evidence"]} | set(profile.get("object_pages", []))
            foreign = [e for e in fld["evidence"] if e.split("#")[0] not in endpoint_docs]
            if foreign:
                findings.append(_f("error", "EVIDENCE_WRONG_PAGE", fw,
                                   f"Field evidence comes from a different endpoint's page ({', '.join(foreign)}); "
                                   "a field must be documented for the endpoint that returns it.",
                                   "Cite the endpoint's own response type, or mark the field unresolved."))
                continue
            segs = fld["source"].split(".")
            root = records_field(spec, d)
            if len(segs) > 1 and root and segs[0].removesuffix("[]") == root:
                inner = ".".join(segs[1:])
                findings.append(_f("error", "FIELD_PATH", fw,
                                   f"Source '{fld['source']}' starts at the top of the response. A field source is read inside one "
                                   f"record of '{root}', so this would come back empty for every record.",
                                   f"Use '{inner}'."))
                mapped.add(fld["output"])  # mapped, just from the wrong root: report it once, as FIELD_PATH
                continue
            ok = True
            whole_path = len(segs) > 1 and names(ftext, fld["source"].replace("[]", ""))  # e.g. `person.email` in a table
            for seg in segs:
                name = seg[:-2] if seg.endswith("[]") else seg
                if not SEG_RE.match(seg):
                    findings.append(_f("error", "POLICY", fw, f"Invalid source path segment '{seg}'.")); ok = False
                elif name in profile.get("denied_fields", []):
                    findings.append(_f("error", "POLICY_DENIED_FIELD", fw, f"Field '{name}' is excluded by data-minimisation policy.")); ok = False
                elif not whole_path and not names(ftext, name):
                    findings.append(name_finding(fw, f"Source field '{name}' is not in the cited evidence ({', '.join(fld['evidence']) or 'none'}).",
                                                 name, fld["evidence"], "Cite the documentation section that defines this field, or mark it unresolved."))
                    ok = False
            if ok:
                mapped.add(fld["output"])
        for out in catalog["required_outputs"]:
            if out not in mapped:
                flagged = any(u["blocking"] and (u["dataset"] in (d["dataset"], None)) and out in u["requirement"] for u in unresolved)
                if not flagged:
                    findings.append(_f("error", "REQUIRED_MAPPING_MISSING", f"{where}.{out}",
                                       f"Required output '{out}' has no evidenced mapping.",
                                       "Provide documentation for this field or remove the dataset."))

    names = [d["dataset"] for d in spec["datasets"]]
    outputs = [f"{d['dataset']}.{f['output']}" for d in spec["datasets"] for f in d["fields"]]
    for item in sorted({x for x in names + outputs if (names + outputs).count(x) > 1}):
        findings.append(_f("error", "DUPLICATE", item, f"'{item}' is defined more than once."))
    for scope, users in needed.items():
        if scope not in a["required_scopes"]:
            findings.append(_f("error", "SCOPE_MISSING", "auth.required_scopes",
                               f"The displayed permissions omit '{scope}', which the client needs for {', '.join(users)}.",
                               "Regenerate; the permission list an admin grants must cover every call the client makes."))
    for scope in a["required_scopes"]:
        if scope not in needed:
            findings.append(_f("warning", "SCOPE_EXTRA", "auth.required_scopes", f"'{scope}' is requested but no generated call needs it."))

    for u in unresolved:
        findings.append(_f("error" if u["blocking"] else "warning", "UNRESOLVED", u["dataset"] or "spec",
                           f"{u['requirement']}: {u['reason']}",
                           "Supply documentation that covers this requirement, then regenerate." if u["blocking"] else ""))
    return _report(findings, spec)


def _check_scope(findings, profile, item, where, needed):
    """The reviewed vendor profile, not the model, decides which permission an endpoint needs."""
    endpoint = f"{item['method']} {item['path']}"
    scope = profile["endpoint_scopes"].get(endpoint)
    if scope is None:
        return  # unapproved endpoint: already reported by _check_endpoint
    needed.setdefault(scope, []).append(endpoint)
    if item["required_scope"] != scope:
        findings.append(_f("error", "SCOPE_MISMATCH", where, f"{endpoint} needs '{scope}', but the specification says '{item['required_scope']}'."))


def _check_endpoint(findings, profile, method, path, text, base, where, ids=()):
    if not PATH_RE.match(path) or ".." in path:
        findings.append(_f("error", "POLICY", where, f"Path {path!r} is not a plain relative API path."))
        return
    if f"{method} {path}" not in profile["approved_read_endpoints"]:
        findings.append(_f("error", "POLICY_ENDPOINT", where, f"{method} {path} is not an approved read endpoint for this vendor.",
                           "Only reviewed read-only endpoints may be used in this prototype."))
    if not endpoint_documented(profile, method, path, text):
        findings.append(_f("error", "UNSUPPORTED_CLAIM", where, f"Cited evidence does not document {method} {path}.",
                           needle=endpoint_needle(profile, method, path), cited=list(ids)))


def _report(findings: list[dict], spec: dict) -> dict:
    errors = [f for f in findings if f["severity"] == "error"]
    return {"status": "blocked" if errors else "valid",
            "error_count": len(errors),
            "warning_count": len(findings) - len(errors),
            "findings": findings}
