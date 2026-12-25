"""Data-driven mock vendor API (generic). Behaviour comes from fixtures/<vendor>/*.json.

Implements what the docs say the real API does for the routes in the fixture: bearer auth check, scope check,
required filters, UTC start-time window, token pagination, and scenario-injected failures (429 with rate-limit
headers, etc.). It records every request for the harness.

The vendor's wire format lives in the fixture's "api" section, not here:
  token_param    query parameter carrying the page token
  end_token      what the next-token field holds on the last page (null, or "" for some vendors)
  page_body      JSON template of one list page; "$records", "$count", "$has_more", "$next", "$prev",
                 "$next_url" and "$prev_url"
                 are filled in. A route may override it (vendors whose endpoints name the records key differently).
  headers        headers sent on every response
  errors         status and JSON body per error kind; "$scope" is replaced by the missing scope
"""
from __future__ import annotations

import copy
import datetime
import json
import urllib.parse
from dataclasses import dataclass


@dataclass
class MockResponse:
    status: int
    headers: dict
    body: bytes


def _ts(value: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def _fill(template, values: dict):
    """Copy a JSON template, replacing any string that is exactly a placeholder key."""
    if isinstance(template, dict):
        return {k: _fill(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [_fill(v, values) for v in template]
    if isinstance(template, str) and template in values:
        return values[template]
    return template


def _delete_path(obj: dict, path: str) -> None:
    *parents, leaf = path.split(".")
    for p in parents:
        obj = obj[p]
    obj.pop(leaf, None)


class MockTransport:
    def __init__(self, fixture: dict, scenario: dict, credential_scopes: list[str]):
        self.fixture = copy.deepcopy(fixture)
        self.scenario = scenario
        self.scopes = set(credential_scopes)
        self.requests: list[dict] = []
        self.route_calls: dict[str, int] = {}
        for m in scenario.get("mutate", []):
            records = self.fixture["routes"][m["route"]]["records"]
            if "delete" in m:
                _delete_path(records[m["index"]], m["delete"])
            if "replace_with" in m:  # same row count, one row duplicated and one lost
                records[m["index"]] = copy.deepcopy(records[m["replace_with"]])

    def _json(self, status: int, body, headers: dict | None = None) -> MockResponse:
        h = {"Content-Type": "application/json", **self.fixture["api"].get("headers", {})}
        h.update(headers or {})
        return MockResponse(status, h, json.dumps(body).encode())

    def _error(self, kind: str, scope: str = "") -> MockResponse:
        err = self.fixture["api"]["errors"][kind]
        return self._json(err["status"], _fill(err["body"], {"$scope": scope}))

    def send(self, method: str, url: str, headers: dict) -> MockResponse:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        base_path = urllib.parse.urlsplit(self.fixture["base_url"]).path.rstrip("/")
        rel = parts.path[len(base_path):] if base_path and parts.path.startswith(base_path + "/") else parts.path
        route_key = f"{method} {rel}"
        n = self.route_calls.get(route_key, 0) + 1
        self.route_calls[route_key] = n
        auth = headers.get("Authorization", "")
        entry = {"method": method, "path": rel, "query_keys": sorted(query), "route_call": n,
                 "host": parts.hostname, "auth_ok": auth == f"Bearer {self.fixture['synthetic_token']}",
                 "headers": {k: v for k, v in headers.items() if k.lower() != "authorization"}}
        entry["required_scope"] = self.fixture["routes"].get(route_key, {}).get("scope")
        self.requests.append(entry)
        resp = self._handle(method, parts, query, route_key, n, entry)
        entry["status"] = resp.status
        return resp

    def _handle(self, method, parts, query, route_key, n, entry) -> MockResponse:
        base = urllib.parse.urlsplit(self.fixture["base_url"])
        if (parts.scheme, parts.hostname) != (base.scheme, base.hostname) or not parts.path.startswith(base.path.rstrip("/") + "/"):
            return self._error("not_found")
        if method != "GET":
            return self._error("method_not_allowed")
        if not entry["auth_ok"]:
            return self._error("unauthenticated")
        if any(headers_value != entry["headers"].get(name) for name, headers_value in self.fixture["api"].get("required_headers", {}).items()):
            return self._error("bad_request")
        route = self.fixture["routes"].get(route_key)
        if route is None:
            return self._error("not_found")
        for inj in self.scenario.get("inject", []):
            calls = inj["calls"]
            hit = (n in calls) if isinstance(calls, list) else (calls.startswith("from:") and n >= int(calls[5:]))
            if inj["route"] == route_key and hit:
                if inj.get("raise") == "timeout":
                    entry["status"] = "timeout"
                    raise TimeoutError("simulated timeout")
                if inj.get("raise") == "connection":
                    entry["status"] = "connection error"
                    raise ConnectionResetError("simulated connection reset")
                if "raw_body" in inj:
                    return MockResponse(inj["status"], {"Content-Type": "application/json"}, inj["raw_body"].encode())
                return self._json(inj["status"], inj.get("body", {}), inj.get("headers"))
        if route.get("scope") and route["scope"] not in self.scopes:
            return self._error("insufficient_scope", route["scope"])
        for k, v in route.get("required_query", {}).items():
            if query.get(k) != v:
                return self._error("permission_denied")
        if "single" in route:
            return self._json(200, route["single"])
        records = route["records"]
        win = route.get("window")
        if win:
            try:
                lo = _ts(query[win["min_param"]]) if win["min_param"] in query else None
                hi = _ts(query[win["max_param"]]) if win["max_param"] in query else None
            except ValueError:
                return self._error("bad_request")
            records = [r for r in records
                       if (lo is None or _ts(r[win["field"]]) >= lo) and (hi is None or _ts(r[win["field"]]) < hi)]
        api = self.fixture["api"]
        param, end = api["token_param"], api.get("end_token")
        size = route["page_size"]
        token = query.get(param, "p1")
        page = int(token[1:]) if token[:1] == "p" and token[1:].isdigit() else 1
        if page < 1 or (page - 1) * size > len(records):
            return self._error("bad_request")
        chunk = records[(page - 1) * size: page * size]
        nxt = f"p{page + 1}" if page * size < len(records) else None
        prev = f"p{page - 1}" if page > 1 else None
        url = f"{parts.scheme}://{parts.hostname}{parts.path}"
        body = _fill(route.get("page_body", api["page_body"]), {
            "$records": chunk, "$count": len(chunk), "$has_more": bool(nxt), "$next": nxt if nxt else end, "$prev": prev if prev else end,
            "$next_url": f"{url}?{param}={nxt}" if nxt else None, "$prev_url": f"{url}?{param}={prev}" if prev else None})
        return self._json(200, body)
