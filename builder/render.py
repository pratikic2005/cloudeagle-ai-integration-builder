"""Deterministic renderer: validated spec → Python client source.

Model-derived values only ever enter the output as Python literals produced by repr() of values that already
passed validation (paths/params/fields match strict regexes). Identical spec → byte-identical code.
"""
from __future__ import annotations

import pprint
import re
from pathlib import Path
from string import Template

from .catalog import datasets_for, records_field
from .spec import spec_hash

TEMPLATE = Path(__file__).parent / "templates" / "connector_v1.py.tmpl"


class RenderError(Exception):
    pass


def _lit(v) -> str:
    return pprint.pformat(v, width=100, sort_dicts=True)


def _query_expr(query: list[dict]) -> str:
    parts = []
    for q in query:
        v = q["value"]
        expr = f"ctx[{v[1:-1]!r}]" if v.startswith("{") and v.endswith("}") else repr(v)
        parts.append(f"{q['param']!r}: {expr}")
    return "{" + ", ".join(parts) + "}"


def _safe_text(text: str, limit: int = 300) -> str:
    """Model prose placed in a docstring: allow only plain characters so it cannot break out."""
    return re.sub(r"[^A-Za-z0-9 ,.;:()/'_\-]", " ", text)[:limit].strip()


def _indent(text: str, n: int = 4) -> str:
    return "\n".join((" " * n + line) if line.strip() else "" for line in text.split("\n"))


def render(spec: dict, profile: dict, validation: dict) -> str:
    if validation.get("status") != "valid":
        raise RenderError("refusing to render: specification has not passed validation")
    methods = []
    ctx_lines = ["def resolve_context(self) -> dict:",
                 '    """Context values needed by dataset queries (from documented calls)."""',
                 "    ctx = {}"]
    for c in spec["context"]:
        ctx_lines += [f"    # {c['method']} {c['path']}  evidence: {', '.join(c['evidence'])}",
                      f"    value = _dig(self._get({c['path']!r}, {{}}), {c['extract']!r})",
                      "    if not isinstance(value, str) or not value:",
                      f"        raise ConnectorError('missing_data', {('context value ' + c['name'] + ' not found in response')!r})",
                      f"    ctx[{c['name']!r}] = value"]
    ctx_lines.append("    return ctx")
    methods.append("\n".join(ctx_lines))

    dataset_methods = {}
    catalog = datasets_for(profile)
    for d in spec["datasets"]:
        name = f"fetch_{d['dataset']}"
        dataset_methods[d["dataset"]] = name
        fields = {f["output"]: f["source"] for f in d["fields"]}
        required = [o for o in catalog[d["dataset"]]["required_outputs"] if o in fields]
        methods.append("\n".join([
            f"def {name}(self, ctx: dict) -> DatasetResult:",
            f'    """{d["method"]} {d["path"]}  (scope: {d["required_scope"]})',
            "",
            f"    {_safe_text(d['access_note'])}",
            f"    Evidence: {', '.join(d['evidence'])}",
            '    """',
            f"    query = {_query_expr(d['query'])}",
            "    fields = {\n" + "".join(f"        {k!r}: {v!r},\n" for k, v in fields.items()) + "    }",
            f"    required = {required!r}",
            f"    return self._collect({d['dataset']!r}, {d['path']!r}, query, fields, required, {records_field(spec, d)!r})",
        ]))

    evidence = {
        "auth": spec["auth"]["evidence"], "pagination": spec["pagination"]["evidence"],
        "rate_limit": spec["rate_limit"]["evidence"],
        **{f"context.{c['name']}": c["evidence"] for c in spec["context"]},
        **{f"{d['dataset']}.endpoint": d["evidence"] for d in spec["datasets"]},
        **{f"{d['dataset']}.{f['output']}": f["evidence"] for d in spec["datasets"] for f in d["fields"]},
    }
    p, r, a = spec["pagination"], spec["rate_limit"], spec["auth"]
    values = {
        "DISPLAY_NAME": profile["display_name"],
        "SPEC_HASH": spec_hash(spec),
        "DATASET_LIST": ", ".join(dataset_methods) or "(none)",
        "DATASETS_REPR": repr(list(dataset_methods)),
        "BASE_URL": repr(profile["api_base_url"]),
        "SECRET_REF": repr(profile["secret_ref"]),
        "AUTH_HEADER": repr(a["header"]),
        "TOKEN_PREFIX": repr(a["token_prefix"]),
        "REQUIRED_SCOPES": repr(a["required_scopes"]),
        "PAGE_TOKEN_PARAM": repr(p["token_param"] if p["style"] == "page_token" else None),
        "NEXT_TOKEN_FIELD": repr(p["next_token_field"] if p["style"] == "page_token" else None),
        "END_VALUES": repr(list(profile.get("pagination", {}).get("end_values", [None]))),
        "MISSING_IS_END": repr(bool(profile.get("pagination", {}).get("missing_is_end", False))),
        "ERROR_ENVELOPE": _lit(profile.get("error_envelope")),
        "STATIC_HEADERS": repr(dict(profile.get("static_headers", {}))),
        "RATE_LIMIT_STATUS": repr(r["status_code"]),
        "RETRY_AFTER_HEADER": repr(r["retry_after_header"]),
        "RATE_LIMIT_RESET_HEADER": repr(r["reset_header"]),
        "EVIDENCE": _lit(evidence),
        "LOGGER_NAME": repr(f"connector.{profile['vendor']}"),
        "METHODS": "\n\n".join(_indent(m) for m in methods),
        "DATASET_METHODS": repr(dataset_methods),
    }
    code = Template(TEMPLATE.read_text(encoding="utf-8")).substitute(values)
    compile(code, f"{profile['vendor']}_connector.py", "exec")  # syntax gate
    return code
