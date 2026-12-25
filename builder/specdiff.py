"""Structural diff between two connector specifications.

Used to show exactly what a "Fix with Gemini" request changed. Lists of objects are matched by their natural key
(dataset name, field output, query parameter, context name) and lists of strings are compared as sets, so reordering
alone is never reported. Each change is {path, kind, ...}; kind is "evidence" for citation lists.
"""
from __future__ import annotations

import json

KEYS = {"datasets": "dataset", "fields": "output", "context": "name", "query": "param"}
SHORT = 160


def _short(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= SHORT else text[:SHORT - 1] + "…"


def diff_specs(old, new, path: str = "") -> list[dict]:
    changes: list[dict] = []
    for key in sorted(set(old) | set(new)):
        here = f"{path}.{key}" if path else key
        if key not in old:
            changes.append({"path": here, "kind": "added", "after": _short(new[key])})
        elif key not in new:
            changes.append({"path": here, "kind": "removed", "before": _short(old[key])})
        else:
            changes += _diff_value(key, old[key], new[key], here)
    return changes


def _diff_value(key: str, a, b, path: str) -> list[dict]:
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        return diff_specs(a, b, path)
    if isinstance(a, list) and isinstance(b, list):
        if all(isinstance(x, str) for x in a + b):
            return [{"path": path, "kind": "evidence" if key == "evidence" else "list",
                     "added": [x for x in b if x not in a], "removed": [x for x in a if x not in b]}]
        ident = KEYS.get(key)
        if ident and all(isinstance(x, dict) and ident in x for x in a + b):
            old_by, new_by = {x[ident]: x for x in a}, {x[ident]: x for x in b}
            changes = []
            for name in list(old_by) + [n for n in new_by if n not in old_by]:
                here = f"{path}[{name}]"
                if name not in new_by:
                    changes.append({"path": here, "kind": "removed", "before": _short(old_by[name])})
                elif name not in old_by:
                    changes.append({"path": here, "kind": "added", "after": _short(new_by[name])})
                else:
                    changes += diff_specs(old_by[name], new_by[name], here)
            return changes
    return [{"path": path, "kind": "value", "before": _short(a), "after": _short(b)}]


def only_evidence_changed(changes: list[dict]) -> bool:
    """True when the only differences are added/removed citations."""
    return all(c["kind"] == "evidence" for c in changes)
