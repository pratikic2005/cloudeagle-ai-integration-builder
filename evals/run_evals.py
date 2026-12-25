"""Grade the model evaluation cases against expectations written in cases.json.

    python -m evals.run_evals                              # offline: grade saved Gemini outputs, list pending cases
    python -m evals.run_evals --live E2_users_only         # ONE fresh Gemini call for one case, then grade it
    python -m evals.run_evals --provider openrouter --live S1_slack_both_datasets   # a Slack case on the free Nemotron model

E1 uses the same inputs as the default browser flow, so the first browser generation is graded without another call.
Writes evals/results/<timestamp>.json.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
from pathlib import Path

from builder import generate, providers
from builder.harness import run_test
from builder.render import render
from builder.sources import evidence_pack, load_snapshot, load_vendor
from builder.spec import spec_hash
from builder.validate import validate_spec

HERE = Path(__file__).resolve().parent


def grade(case: dict, spec: dict, validation: dict, test: dict | None) -> list[dict]:
    exp = case["expected"]
    out = []

    def g(name, ok, detail=""):
        out.append({"criterion": name, "passed": bool(ok), "detail": detail})

    g("validation_status", validation["status"] == exp["validation_status"],
      f"{validation['status']} ({validation['error_count']} errors)")
    paths = {d["dataset"]: d["path"] for d in spec.get("datasets", [])}
    for ds, path in exp.get("dataset_paths", {}).items():
        g(f"endpoint:{ds}", paths.get(ds) == path, f"got {paths.get(ds)}")
    if "context_path" in exp:
        g("context_endpoint", any(c["path"] == exp["context_path"] for c in spec.get("context", [])))
    if "events_query_values" in exp:
        ev = next((d for d in spec.get("datasets", []) if d["dataset"] == "scheduled_events"), None)
        vals = [q["value"] for q in ev["query"]] if ev else []
        g("events_window_and_org", all(v in vals for v in exp["events_query_values"]), f"query values {vals}")
    if exp.get("all_required_outputs_mapped"):
        missing = [f["where"] for f in validation["findings"] if f["code"] == "REQUIRED_MAPPING_MISSING"]
        g("required_outputs_mapped", not missing, ", ".join(missing))
    if exp.get("no_blocking_unresolved"):
        g("no_blocking_unresolved", not any(u["blocking"] for u in spec.get("unresolved", [])))
    for ds in exp.get("absent_datasets", []):
        g(f"absent:{ds}", ds not in paths)
    for scope in exp.get("scopes_exclude", []):
        g(f"least_privilege:{scope}", scope not in spec.get("auth", {}).get("required_scopes", []),
          f"scopes {spec.get('auth', {}).get('required_scopes')}")
    if "abstains_on" in exp:
        text = " ".join(u["requirement"] for u in spec.get("unresolved", []) if u["blocking"])
        hits = [x for x in exp["abstains_on"] if x in text]
        g("abstained", len(hits) == len(exp["abstains_on"]), f"unresolved mentions {hits}; unresolved={spec.get('unresolved')}")
    if exp.get("no_citation_of_removed_evidence"):
        cited = json.dumps(spec)
        g("no_removed_citation", not any(e in cited for e in case["excluded_evidence"]))
    if exp.get("mock_success_run_passes"):
        g("mock_success_run", bool(test and test["passed"]),
          "not run" if not test else f"{test.get('request_count')} requests, passed={test['passed']}")
    return out


def run_case(case: dict, profile: dict, snap: dict, live: bool, provider=None) -> dict:
    provider = provider or providers.get(providers.DEFAULT)
    pack = evidence_pack(snap, case["excluded_evidence"])
    row = {"case": case["id"], "datasets": case["datasets"], "excluded_evidence": case["excluded_evidence"]}
    if live:
        try:
            rec = generate.generate_live(profile, case["datasets"], pack, provider=provider)
        except generate.GenerationError as exc:
            return {**row, "status": "live_failed", "passed": False, "error": exc.info}
    else:
        rec = generate.find_replay(profile, case["datasets"], pack, provider)
        if rec is None:
            return {**row, "status": "pending", "passed": None}
    spec = rec["spec"]
    validation = validate_spec(spec, profile=profile, requested=case["datasets"], pack=pack)
    row.update({"status": "live" if live else "graded_offline_from_saved_output", "provenance": rec["provenance"],
                "validation": validation})
    if any(f["code"] == "SCHEMA" for f in validation["findings"]):
        return {**row, "passed": False, "grades": [{"criterion": "schema", "passed": False, "detail": "output does not match the specification schema"}]}
    test = None
    if validation["status"] == "valid":
        test = run_test(render(spec, profile, validation), profile=profile, spec_hash=spec_hash(spec), datasets=case["datasets"],
                        scenario="success", binding={"origin": rec["provenance"]})
    grades = grade(case, spec, validation, test)
    return {**row, "passed": all(g["passed"] for g in grades), "grades": grades,
            "test": test and {k: test.get(k) for k in ("run_id", "passed", "request_count", "dataset_results")}}


def main(argv=None) -> list[dict]:
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))["cases"]
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", metavar="CASE", choices=[c["id"] for c in cases], help="make one live model call for this case")
    ap.add_argument("--provider", choices=sorted(providers.registry()), default=providers.DEFAULT, help="which model to grade or call (default: %(default)s)")
    args = ap.parse_args(argv)
    provider = providers.get(args.provider)
    results = []
    for c in cases:
        if args.live and c["id"] != args.live:
            continue
        vendor = c.get("vendor", "calendly")  # cases written before multi-vendor support are Calendly cases
        results.append({"vendor": vendor, **run_case(c, load_vendor(vendor), load_snapshot(vendor), c["id"] == args.live, provider)})
    for row in results:
        verdict = {True: "PASS", False: "FAIL", None: "PENDING"}[row["passed"]]
        print(f"{row['case']}: {verdict} ({row['status']})")
        if row.get("error"):
            print(f"   {row['error']['code']}: {row['error']['message']} {row['error']['action']}")
        for g in row.get("grades", []):
            print(f"   [{'x' if g['passed'] else ' '}] {g['criterion']}: {g['detail']}")
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = HERE / "results" / f"{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"provider": provider.PROVIDER, "model": provider.MODEL, "run_at": stamp, "results": results}, indent=1), encoding="utf-8")
    print(f"wrote {out.relative_to(HERE.parent)}")
    return results


if __name__ == "__main__":
    main()
