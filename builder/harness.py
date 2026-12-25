"""Test harness (parent side): runs the generated connector in an isolated subprocess against the mock
transport, then computes checks and an admin-facing diagnosis from the raw facts it reports.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = Path(os.environ.get("RUNS_DIR") or ROOT / "runs")  # a read-only host sets RUNS_DIR to a writable folder
RUN_TIMEOUT_S = 30
MAX_KEPT_RUNS = 300
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def load_fixture(vendor: str) -> tuple[dict, dict]:
    d = ROOT / "fixtures" / vendor
    return (json.loads((d / "synthetic_org.json").read_text(encoding="utf-8")),
            json.loads((d / "scenarios.json").read_text(encoding="utf-8")))


def prune_runs(keep: int = MAX_KEPT_RUNS) -> None:
    """Evidence folders are named by timestamp. Drop the oldest so a long-lived server cannot fill its disk."""
    if RUNS.exists():
        for old in sorted(p for p in RUNS.iterdir() if p.is_dir())[:-keep]:
            shutil.rmtree(old, ignore_errors=True)


def run_test(code: str, *, profile: dict, spec_hash: str, datasets: list[str], scenario: str,
             credential_scopes: list[str] | None = None, persist: bool = True,
             binding: dict | None = None) -> dict:
    fixture, scenarios = load_fixture(profile["vendor"])
    if scenario not in scenarios:
        raise ValueError(f"unknown scenario {scenario}")
    scopes = fixture["all_scopes"] if credential_scopes is None else credential_scopes
    run_id = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    prune_runs()
    connector_path = run_dir / f"{profile['vendor']}_connector.py"
    connector_path.write_text(code, encoding="utf-8")
    cfg = {"connector_path": str(connector_path), "mock_path": str(ROOT / "builder" / "mock_transport.py"),
           "fixture": fixture, "scenario": scenarios[scenario], "credential_scopes": scopes,
           "secret_ref": profile["secret_ref"], "datasets": datasets, "window": fixture["window"]}
    started = _dt.datetime.now(_dt.timezone.utc)
    try:
        proc = subprocess.run([sys.executable, "-I", str(ROOT / "builder" / "harness_runner.py")],
                              input=json.dumps(cfg), capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        raw = json.loads(proc.stdout) if proc.returncode == 0 else None
        crash = None if raw else (proc.stderr[-2000:] or f"exit code {proc.returncode}")
    except subprocess.TimeoutExpired:
        raw, crash = None, f"harness timed out after {RUN_TIMEOUT_S}s"
    elapsed_ms = int((_dt.datetime.now(_dt.timezone.utc) - started).total_seconds() * 1000)

    report = {"run_id": run_id, "spec_hash": spec_hash, "scenario": scenario,
              "scenario_label": scenarios[scenario]["label"], "scenario_description": scenarios[scenario]["description"],
              "credential_scopes": scopes, "datasets": datasets, "window": fixture["window"],
              "fixture_label": fixture["label"], "started_at": started.isoformat(timespec="seconds"),
              "elapsed_ms": elapsed_ms, "execution": "mock transport, isolated subprocess (python -I), network disabled"}
    report.update(binding or {})  # what this evidence belongs to: credential revision, specification origin
    if crash:
        report.update({"passed": False, "crash": crash, "checks": [
            {"id": "harness", "label": "Connector ran to completion", "passed": False, "required": True, "detail": "Connector crashed"}],
            "diagnosis": {"title": "The generated connector crashed", "cause": "See crash output.",
                          "action": "Regenerate the connector; if it persists this is a template bug.", "fix": None}})
    else:
        report.update(_evaluate(raw, fixture, profile, datasets, scopes))
    if persist:
        (run_dir / "result.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def _evaluate(raw: dict, fixture: dict, profile: dict, datasets: list[str], scopes: list[str]) -> dict:
    res = raw["result"]
    reqs = raw["requests"]
    logs = "\n".join(raw["logs"])
    checks = []

    def check(cid, label, passed, detail=""):
        checks.append({"id": cid, "label": label, "passed": bool(passed), "required": True, "detail": detail})

    check("isolation", "Ran isolated with network disabled", raw["network_blocked"], "outbound connections raise inside the subprocess")
    check("read_only", "Only read (GET) requests were made", all(r["method"] == "GET" for r in reqs), f"{len(reqs)} requests")
    host = urllib.parse.urlsplit(profile["api_base_url"]).hostname
    check("approved_host", f"All requests went to {host}", all(r["host"] == host for r in reqs))
    check("auth", "Auth header built from secret reference", reqs and all(r["auth_ok"] for r in reqs)
          and raw["secret_refs_resolved"] == [profile["secret_ref"]],
          f"secret ref {profile['secret_ref']} → synthetic token; value never logged")
    used = {r["required_scope"] for r in reqs if r.get("required_scope")}
    check("scopes_cover", "Displayed permissions cover every call the client made", used <= set(raw["declared_scopes"]),
          f"needed {', '.join(sorted(used))}")
    ctx_err = res.get("context_error")
    ui = profile.get("ui", {})
    context_calls = sorted({f"GET {r['path']}" for r in reqs if f"GET {r['path']}" in fixture.get("context_routes", [])})
    check("context", ui.get("context_check", "Context resolved"), not ctx_err,
          (ctx_err or {}).get("message", ", ".join(context_calls) or "no context call needed"))
    total_records = 0
    for name in datasets:
        d = res["datasets"][name]
        total_records += d["record_count"]
        exp = fixture["expected"][name]
        check(f"{name}_complete", f"{name}: all expected records retrieved",
              d["status"] == "ok" and d["record_count"] == exp, f"{d['record_count']} of {exp} expected; status {d['status']}")
        minp = fixture["expected"]["min_pages"][name]
        check(f"{name}_pagination", f"{name}: pagination traversed", d["pages"] >= minp and not d["error"],
              f"{d['pages']} pages (fixture spans {minp})")
        problems = _compare(d["records"], name, fixture)
        check(f"{name}_exact", f"{name}: identities and mapped values match the fixture", not problems,
              "; ".join(problems[:4]) or f"{exp} distinct records, every mapped field compared")
    invalid = {n: res["datasets"][n]["invalid_records"] for n in datasets if res["datasets"][n]["invalid_records"]}
    check("required_fields", "Every record has the required fields", not invalid,
          "; ".join(f"{n}: {len(v)} incomplete" for n, v in invalid.items()) or "all present")
    retry_events = res["stats"]["retry_events"]
    max_attempt = max([e["attempt"] for e in retry_events], default=0)
    check("retries_bounded", "Retries stayed within the fixed budget",
          max_attempt <= raw["connector_limits"]["MAX_RETRIES"],
          f"{len(retry_events)} retries, max {max_attempt}/{raw['connector_limits']['MAX_RETRIES']} on one request")
    leaked = [s for s in [fixture["synthetic_token"]] if s in logs]
    emails = EMAIL_RE.findall(logs)
    check("logs_redacted", "Logs contain no secrets, emails or record bodies", not leaked and not emails
          and "Synth" not in logs, f"{len(raw['logs'])} log lines scanned")
    denied = profile.get("denied_fields", [])
    blob = json.dumps(res["datasets"])
    check("data_minimised", "No policy-denied fields retrieved", not any(f'"{f}"' in blob for f in denied)
          and "SYNTHETIC NOTE" not in blob)

    passed = all(c["passed"] for c in checks if c["required"])
    samples = {n: res["datasets"][n]["records"][:10] for n in datasets}
    dataset_summary = {n: {k: v for k, v in res["datasets"][n].items() if k != "records"} for n in datasets}
    return {"passed": passed, "checks": checks, "dataset_results": dataset_summary, "sample_records": samples,
            "request_count": len(reqs), "requests": reqs, "retries": retry_events, "waits_s": raw["waits"],
            "logs": raw["logs"], "context_error": ctx_err, "total_records": total_records,
            "diagnosis": None if passed else _diagnose(res, datasets, invalid, fixture, profile, checks)}


def _compare(records: list[dict], name: str, fixture: dict) -> list[str]:
    """Compare against hand-specified expected records, which do not depend on the specification's mappings."""
    exp = fixture["expected"]
    key = exp["identity"][name]
    want = {r[key]: r for r in exp["records"][name]}
    ids = [r.get(key) if isinstance(r.get(key), str) else repr(r.get(key)) for r in records]

    def short(items):
        return ", ".join(str(i).rsplit("/", 1)[-1] for i in items)

    excluded = [i for i in exp.get("must_exclude", {}).get(name, []) if i in ids]
    found = {
        "duplicate": sorted({i for i in ids if ids.count(i) > 1}),
        "outside the time window": excluded,
        "missing": sorted(set(want) - set(ids)),
        "unexpected": sorted(set(ids) - set(want) - set(excluded)),
        "wrong values in": sorted({f for r, i in zip(records, ids) if i in want for f, v in r.items() if v != want[i].get(f)}),
    }
    return [f"{label}: {short(items)}" for label, items in found.items() if items]


def _diagnose(res, datasets, invalid, fixture, profile, checks) -> dict:
    got = sum(res["datasets"][n]["record_count"] for n in datasets)
    errors = [res["datasets"][n]["error"] for n in datasets if res["datasets"][n]["error"]]
    if res.get("context_error"):
        errors.insert(0, res["context_error"])
    for e in errors:
        missing = (e.get("detail") or {}).get("required_scopes")
        if e["kind"] == "forbidden" and missing:
            help_text = profile.get("ui", {}).get("token_help") or (
                "Ask a {vendor} admin for a token with scopes {scopes}, store it in the {secret_ref} secret, then retest.")
            return {"title": "Access denied: the token is missing a required scope",
                    "cause": f"{profile['display_name']} refused the call for a missing scope. Missing: {', '.join(missing)}.",
                    "action": help_text.format(vendor=profile["display_name"], scopes=", ".join(fixture["all_scopes"]),
                                               secret_ref=profile["secret_ref"]),
                    "fix": "grant_scopes"}
        forbidden_help = profile.get("ui", {}).get("forbidden_help")
        if e["kind"] == "forbidden" and forbidden_help:  # vendors whose 403 does not name the missing permission
            return {"title": "Access denied: the connection lacks a required permission",
                    "cause": f"{profile['display_name']} refused the call: {e['message']}",
                    "action": forbidden_help.format(vendor=profile["display_name"], scopes=", ".join(fixture["all_scopes"]),
                                                    secret_ref=profile["secret_ref"]),
                    "fix": "grant_scopes"}
        if e["kind"] == "forbidden":
            return {"title": "Access denied: the token owner lacks organization access",
                    "cause": e["message"], "action": "Use a token created by an organization admin or owner, then retest.",
                    "fix": "grant_scopes"}
        if e["kind"] == "unauthenticated":
            return {"title": "Authentication failed", "cause": e["message"],
                    "action": "The token is invalid, expired or revoked. Store a new token in the secret, then retest.", "fix": None}
        if e["kind"] == "rate_limited":
            return {"title": "Rate limit persisted beyond the retry budget",
                    "cause": f"{e['message']}. Partial data only ({got} records); partial results are never accepted.",
                    "action": "Wait for the vendor rate-limit window to reset, then retest. No connector change is needed.",
                    "fix": "clear_scenario"}
        if e["kind"] in ("timeout", "transport_error", "server_error"):
            return {"title": "The vendor API could not be reached reliably",
                    "cause": f"{e['message']}. {got} records fetched before the failure are kept as a partial result.",
                    "action": "Check the vendor's status and the network, then retest. Partial results never qualify for preview.",
                    "fix": "clear_scenario"}
        if e["kind"] == "bad_response":
            return {"title": "The vendor API returned an unexpected response shape",
                    "cause": f"{e['message']}. {got} records fetched before the failure are kept as a partial result.",
                    "action": "Compare the response with the current docs. If the API changed, reload the docs and regenerate; otherwise retest.",
                    "fix": "clear_scenario"}
    if invalid:
        return {"title": "Records are missing required fields",
                "cause": "; ".join(f"{n}: {len(v)} record(s) missing {sorted({m for r in v for m in r['missing']})}" for n, v in invalid.items()),
                "action": "Check the field mapping against the docs. If the vendor genuinely omits this field, a product decision is needed before preview.",
                "fix": "clear_scenario"}
    if errors:
        return {"title": "A request failed", "cause": errors[0]["message"], "action": "Inspect the logs and retest.", "fix": "clear_scenario"}
    mismatched = [c["detail"] for c in checks if c["id"].endswith("_exact") and not c["passed"]]
    if mismatched:
        return {"title": "Retrieved records do not match the known test data", "cause": " | ".join(mismatched),
                "action": "Wrong values point to a field mapping: review it against the docs and regenerate. Duplicate or missing rows point to the vendor response or paging.",
                "fix": "clear_scenario"}
    return {"title": "A required check failed", "cause": "See the failed checks.", "action": "Fix the cause and retest.", "fix": None}
