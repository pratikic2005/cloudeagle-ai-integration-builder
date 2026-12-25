"""Connector specification: the only thing the model is allowed to produce.

The JSON schema below is sent to the model as a structured-output constraint and is re-checked locally
(model output is untrusted even when the API enforces the schema).
"""
from __future__ import annotations

import hashlib
import json

_EVID = {"type": "array", "items": {"type": "string"},
         "description": "Evidence chunk IDs (e.g. 'events#query-parameters') whose text supports this item."}
_NSTR = {"type": ["string", "null"]}


def _obj(props: dict, desc: str | None = None) -> dict:
    o = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    if desc:
        o["description"] = desc
    return o


def spec_schema(profile: dict) -> dict:
    """The specification schema for one vendor. Only the enums (dataset names, context names) and, for vendors whose
    endpoints each use their own records key, the place of `records_field` depend on the vendor profile."""
    dataset_names = list(profile["datasets"])
    context_names = list(profile.get("context_values", {}))
    per_dataset = profile.get("records_field") == "per_dataset"
    pagination = {
        "style": {"type": "string", "enum": ["page_token", "none"]},
        "token_param": _NSTR,
        "next_token_field": {"type": ["string", "null"], "description": "Dot path in the response body, e.g. 'pagination.next_page_token'."},
        "records_field": {"type": "string", "description": "Top-level response key holding the list of records."},
        "evidence": _EVID,
    }
    if per_dataset:
        del pagination["records_field"]
    dataset = {
        "dataset": {"type": "string", "enum": dataset_names},
        "method": {"type": "string", "enum": ["GET"]},
        "path": {"type": "string", "description": "Path relative to base_url, starting with '/' (for example '/things'). Never a full URL."},
    }
    if per_dataset:
        dataset["records_field"] = {"type": "string", "description": "Top-level response key holding this endpoint's list of records."}
    tokens = ", ".join(f"'{{{n}}}'" for n in context_names + ["window_start", "window_end"])
    dataset.update({
        "query": {"type": "array", "items": _obj({
            "param": {"type": "string"},
            "value": {"type": "string", "description": f"A context token such as {tokens}, or a short literal."},
            "evidence": _EVID,
        })},
        "required_scope": _NSTR,
        "access_note": {"type": "string", "description": "Who can call this and what scope of records it returns, per the docs."},
        "fields": {"type": "array", "items": _obj({
            "output": {"type": "string"},
            "source": {"type": "string", "description": "Dot path within one record; use '[]' to map over a list, e.g. 'event_memberships[].user'."},
            "evidence": _EVID,
        })},
        "evidence": _EVID,
    })
    return _obj({
        "vendor": {"type": "string"},
        "base_url": {"type": "string", "description": "API base URL exactly as documented, no trailing slash."},
        "auth": _obj({
            "scheme": {"type": "string", "enum": ["bearer", "unsupported"]},
            "header": {"type": "string"},
            "token_prefix": {"type": "string", "description": "e.g. 'Bearer'"},
            "required_scopes": {"type": "array", "items": {"type": "string"}},
            "evidence": _EVID,
        }),
        "pagination": _obj(pagination),
        "rate_limit": _obj({
            "status_code": {"type": "integer"},
            "reset_header": _NSTR,
            "retry_after_header": _NSTR,
            "evidence": _EVID,
        }),
        "context": {"type": "array", "items": _obj({
            "name": {"type": "string", "enum": context_names},
            "method": {"type": "string", "enum": ["GET"]},
            "path": {"type": "string", "description": "Path relative to base_url, starting with '/' (for example '/things'). Never a full URL."},
            "extract": {"type": "string", "description": "Dot path in the response body to the value."},
            "required_scope": _NSTR,
            "evidence": _EVID,
        })},
        "datasets": {"type": "array", "items": _obj(dataset)},
        "unresolved": {"type": "array", "items": _obj({
            "requirement": {"type": "string"},
            "dataset": _NSTR,
            "reason": {"type": "string"},
            "blocking": {"type": "boolean"},
        })},
        "assumptions": {"type": "array", "items": {"type": "string"}},
    })


def check_schema(value, schema: dict, path="$") -> list[str]:
    """Minimal JSON-schema subset checker (type, enum, required, additionalProperties, items)."""
    errs: list[str] = []
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    pytype = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}
    if types != [None] and not any(
            isinstance(value, pytype[t]) and not (t == "integer" and isinstance(value, bool)) for t in types):
        return [f"{path}: expected {'/'.join(types)}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing '{k}'")
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    errs.append(f"{path}: unexpected '{k}'")
        for k, sub in props.items():
            if k in value:
                errs.extend(check_schema(value[k], sub, f"{path}.{k}"))
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            errs.extend(check_schema(item, schema["items"], f"{path}[{i}]"))
    return errs


def spec_hash(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
