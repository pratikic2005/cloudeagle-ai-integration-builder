"""Single-admin session state for the prototype, with the gating rules enforced here (not in the UI).

Invalidation: changing the source, datasets or evidence clears the connector; regenerating the connector
(new spec hash) clears test runs and approval. Preview approval requires the latest run on the current spec hash
to have passed every required check.
"""
from __future__ import annotations

import copy
import datetime as _dt
import difflib
import threading

from builder import generate, providers
from builder.catalog import datasets_for
from builder.harness import load_fixture, run_test
from builder.render import render
from builder.sources import (SourceError, build_snapshot, compare_to_snapshot, evidence_pack, list_vendors, load_snapshot,
                             load_vendor, vendor_for_url, vendor_status)
from builder.spec import spec_hash
from builder.specdiff import diff_specs
from builder.validate import validate_spec

STALE_CREDENTIAL = "Credentials changed — retest required"
MAX_REPAIRS = 2                       # "Fix with Gemini" requests per connector before a fresh generation is needed
REPAIRABLE_ORIGINS = ("live", "replay")  # the hand-written example is never sent to a model
MAX_VERSIONS = 10                     # connector versions kept per documentation and dataset selection
MAX_DIFF_LINES = 600                  # code diff lines returned to the browser
# Failures where the provider refused or never answered, so no output was produced: they do not use up anyone's hourly
# allowance. A timeout still counts, because the model may have done the work before the connection gave up.
NOT_COUNTED_FAILURES = ("provider_unavailable", "quota_exhausted", "network_error")


class GateError(Exception):
    """Raised when an action is not allowed in the current state (HTTP 409)."""


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


class Session:
    def __init__(self, quota=None):
        self.quota = quota             # optional server-wide LiveQuota shared by all sessions
        self.lock = threading.RLock()
        self.inflight = None
        self.input_revision = 0        # bumps when source/datasets/evidence change
        self.credential_revision = 0   # bumps on every actual credential change; never reused
        self.reset()

    def reset(self):
        self.input_revision += 1
        self.credential_revision += 1
        self.generation_error = None
        self.vendor = None
        self.profile = None
        self.source = None          # {mode, url, label, retrieved_at, pages, drift}
        self.snapshot = None
        self.datasets = []
        self.excluded = []
        self.credential = "full"
        self._clear_connector()
        self.versions = []          # every connector generated for the current documentation and dataset selection
        self.version_counter = 0
        self.events = []

    def _clear_connector(self):
        self.generation = None
        self.validation = None
        self.code = None
        self.spec_hash = None
        self.render_error = None
        self.runs = []
        self.approval = None

    def _note(self, text):
        self.events.append({"at": _now(), "text": text})
        self.events = self.events[-30:]

    def _invalidate(self, why):
        if self.generation or self.runs or self.approval:
            parts = ["connector"] + (["test results"] if self.runs else []) + (["preview approval"] if self.approval else [])
            self._note(f"{why}: previous {', '.join(parts)} invalidated.")
        self._clear_connector()

    # ---- step 1: source
    @property
    def presets(self) -> dict:
        return self.profile["credential_presets"] if self.profile else {}

    def set_source(self, url: str, mode: str):
        vendor = vendor_for_url(url)
        if not vendor:
            hosts = [h for v in list_vendors() if v["ready"] for h in v["allowed_doc_hosts"]]
            raise GateError("This documentation URL is not from a supported official source. "
                            f"Supported documentation hosts: {', '.join(hosts) or 'none configured'}.")
        status = vendor_status(vendor)
        if not status["ready"]:  # a profile alone is not enough: the builder also needs saved docs and a test fixture
            raise GateError(f"{status['display_name']} is configured but not ready to use yet: {'; '.join(status['missing'])}. "
                            "See docs/ADDING_A_VENDOR.md.")
        profile = load_vendor(vendor)
        captured = load_snapshot(vendor)
        if mode == "live":
            try:
                snap = build_snapshot(vendor)
            except SourceError as exc:
                raise GateError(f"Live retrieval failed ({exc}). Use the captured official snapshot instead.") from exc
            drift = compare_to_snapshot(snap, captured)
            label = f"Curated {profile['display_name']} documentation set, refreshed from the official site at {snap['retrieved_at']}"
        elif mode == "captured":
            snap, drift = captured, None
            label = f"Curated {profile['display_name']} documentation set, saved copy (retrieved {captured['retrieved_at']})"
        else:
            raise GateError("unknown source mode")
        self._invalidate("Documentation source changed")
        self._clear_versions()
        self.input_revision += 1
        self.generation_error = None
        if vendor != self.vendor:  # a new vendor starts with all of its datasets and a full-scope simulated token
            self.datasets = list(datasets_for(profile))
            self.credential = "full"
            self.credential_revision += 1
        self.vendor, self.profile, self.snapshot = vendor, profile, snap
        self.excluded = []
        self.source = {"mode": mode, "url": url, "label": label, "retrieved_at": snap["retrieved_at"],
                       "method": snap["method"], "pages": snap["pages"], "drift": drift,
                       "chunk_count": len(snap["chunks"])}
        self._note(label)

    # ---- step 2: datasets + evidence
    def set_inputs(self, datasets: list[str], excluded: list[str]):
        self._require(self.snapshot, "Choose a documentation source first.")
        datasets = [d for d in datasets_for(self.profile) if d in datasets]
        if not datasets:
            raise GateError("Select at least one dataset.")
        known = {c["id"] for c in self.snapshot["chunks"]}
        excluded = sorted(e for e in set(excluded) if e in known)
        if datasets != self.datasets or excluded != self.excluded:
            self._invalidate("Requested datasets or documentation changed")
            self._clear_versions()
            self.input_revision += 1
            self.generation_error = None
        self.datasets, self.excluded = datasets, excluded

    def pack(self):
        return evidence_pack(self.snapshot, self.excluded)

    # ---- step 3: generate (and "fix")
    def generate(self, mode: str, provider_id: str = providers.DEFAULT, user_quota=None):
        """Must be called WITHOUT holding the session lock: the provider call can take minutes.

        Modes: live | replay | example, plus repair (one explicit extra request that sends the validator's findings
        back to the model) and repair_replay (a saved fix for exactly this specification and these findings).
        `provider_id` picks the model adapter (see builder/providers).
        """
        parent = findings = parent_hash = None
        with self.lock:
            if self.inflight:
                raise GateError("A generation is already running. This click was ignored; no second request was sent.")
            self._require(self.snapshot, "Choose a documentation source first.")
            if mode not in ("live", "replay", "example", "repair", "repair_replay"):
                raise GateError("unknown generation mode")
            try:
                provider = providers.get(provider_id)
            except ValueError as exc:
                raise GateError(str(exc)) from exc
            profile, datasets, pack, revision = self.profile, list(self.datasets), self.pack(), self.input_revision
            if mode == "replay":
                rec = generate.find_replay(profile, datasets, pack, provider)
                if rec is None:
                    raise GateError(f"No saved {provider.LABEL} output matches this exact vendor, documentation, dataset selection, "
                                    "model and prompt version.")
                return self._apply(rec, pack)
            if mode == "example":
                self._require(generate.has_example(profile), f"There is no hand-written example for {profile['display_name']}.")
                return self._apply(generate.example_spec(profile, datasets), pack)
            if mode in ("repair", "repair_replay"):
                reason = self._repair_block_reason()
                if reason:
                    raise GateError(reason)
                parent, findings, parent_hash = self.generation, self._repair_findings(), self.spec_hash
                if mode == "repair_replay":
                    rec = generate.find_repair_replay(profile, datasets, pack, parent, findings, provider)
                    if rec is None:
                        raise GateError("No saved fix matches this exact specification and these findings.")
                    return self._apply(rec, pack)
            reserved = self._reserve_live_call(provider, user_quota)
            self.generation_error = None
            self.inflight = {"started_at": _now(), "model": provider.MODEL, "provider": provider.LABEL, "kind": "repair" if parent else "generate"}
        noun = "Fix" if parent else "Generation"
        try:
            rec = (generate.repair_live(profile, datasets, pack, parent, findings, provider=provider) if parent
                   else generate.generate_live(profile, datasets, pack, provider=provider))
        except generate.GenerationError as exc:
            if exc.info.get("code") in NOT_COUNTED_FAILURES:
                for quota in reserved:
                    quota.refund()
            with self.lock:
                self.generation_error = {**exc.info, "kind": "repair" if parent else "generate", "provider": provider.LABEL}
                self._note(f"Live {provider.LABEL} {noun.lower()} attempt {exc.info['attempt_id'] or '(not sent)'} failed: {exc.info['code']}.")
            raise GateError(f"{noun} failed: {exc}") from exc
        finally:
            with self.lock:
                self.inflight = None
        with self.lock:
            if revision != self.input_revision:
                raise GateError("The source or selection changed while the model was running. The output was saved but not "
                                "applied; restore the selection and use the saved replay.")
            if parent and self.spec_hash != parent_hash:
                raise GateError("The connector changed while the model was fixing it. The output was saved but not applied.")
            self._apply(rec, pack)

    # ---- "Fix with Gemini": rules shared by the button state and the server-side check
    def _repair_round(self) -> int:
        return ((self.generation or {}).get("provenance", {}).get("repair") or {}).get("round", 0)

    def _repair_findings(self) -> list[dict]:
        return [f for f in self.validation["findings"] if f["severity"] == "error"]

    def _repair_block_reason(self) -> str | None:
        """Why a fix cannot be requested right now, or None if it can."""
        if not self.generation:
            return "There is no connector to fix."
        if self.validation["status"] == "valid":
            return "This connector already passes validation."
        if self.generation["provenance"]["mode"] not in REPAIRABLE_ORIGINS:
            return "Only model output can be sent back for a fix, not the hand-written example."
        if any(f["code"] == "SCHEMA" for f in self.validation["findings"]):
            return "The output did not match the specification format. Generate again instead."
        if self._repair_round() >= MAX_REPAIRS:
            return f"The model has already had {MAX_REPAIRS} tries at fixing this connector. Generate again for a fresh attempt."
        return None

    def _repair_view(self) -> dict:
        if not self.generation or self.validation["status"] == "valid" or self.generation["provenance"]["mode"] == "example":
            return {"applicable": False}
        reason = self._repair_block_reason()
        options = []
        for provider in providers.registry().values():
            gate = provider.status()
            replay = None
            if reason is None:
                found = generate.find_repair_replay(self.profile, self.datasets, self.pack(), self.generation, self._repair_findings(), provider)
                replay = found and {k: found["provenance"].get(k) for k in ("attempt_id", "created_at", "model_returned")}
            options.append({"provider": provider.ID, "label": provider.LABEL, "model": provider.MODEL, "ready": gate["ready"],
                            "message": gate["message"], "replay": replay})
        return {"applicable": True, "blocked_reason": reason, "round": self._repair_round(), "max": MAX_REPAIRS,
                "findings": len(self._repair_findings()), "options": options}

    def _providers_view(self, pack) -> list[dict]:
        """Every model adapter with its readiness and, for the current inputs, any saved output that can be replayed."""
        rows = []
        for provider in providers.registry().values():
            replay = generate.find_replay(self.profile, self.datasets, pack, provider) if self.snapshot else None
            rows.append({**provider.status(), "id": provider.ID, "label": provider.LABEL, "model": provider.MODEL, "tier_note": provider.TIER_NOTE,
                         "replay": replay and {k: replay["provenance"].get(k) for k in ("attempt_id", "created_at", "model_returned", "output_sha256")}})
        return rows

    def _reserve_live_call(self, provider, user_quota=None):
        """Count a live call against the signed-in person's cap and the server-wide hourly cap. A misconfigured server
        makes no call, so it costs nothing."""
        if not provider.status()["ready"]:
            return []
        if user_quota and not user_quota.take():
            minutes = -(-user_quota.retry_in_s() // 60)
            raise GateError(f"You can start {user_quota.per_hour} live generation(s) per hour and you have used them. "
                            f"Try again in about {minutes} minute(s), or use the saved replay or the example.")
        if not self.quota:
            return [user_quota] if user_quota else []
        if not self.quota.take():
            if user_quota:
                user_quota.refund()  # the server-wide cap refused it, so it must not count against the person either
            minutes = -(-self.quota.retry_in_s() // 60)
            raise GateError(f"This server allows {self.quota.per_hour} live generations per hour and the limit is reached. "
                            f"Try again in about {minutes} minute(s), or use the saved replay or the example.")
        return [q for q in (user_quota, self.quota) if q]

    def _apply(self, rec, pack):
        """Validate and render one specification. Earlier test evidence never carries over to a new generation."""
        n = self.version_counter + 1
        previous = self._current_version()
        if previous and self.approval:
            previous["approval"] = {**previous["approval"], "status": "cancelled", "reason": f"v{n} was created"}
        self._invalidate("Connector regenerated")
        self.generation_error = None
        self.generation = rec
        self.spec_hash = spec_hash(rec["spec"])
        self.validation = validate_spec(rec["spec"], profile=self.profile, requested=self.datasets, pack=pack)
        if self.validation["status"] == "valid":
            self.code = render(rec["spec"], self.profile, self.validation)
        self.version_counter = n
        self.versions.append({"n": n, "created_at": _now(), "generation": rec, "spec_hash": self.spec_hash,
                              "validation_status": self.validation["status"], "error_count": self.validation["error_count"],
                              "code": self.code, "restored_from": rec["provenance"].get("restored_from"),
                              "runs": [], "approval": None})
        self.versions = self.versions[-MAX_VERSIONS:]
        self._note(f"v{n} · {rec['provenance']['label']}: specification {self.spec_hash[:12]} → validation {self.validation['status']}.")

    # ---- connector versions
    def _clear_versions(self):
        if self.versions:
            self._note(f"Version history cleared ({len(self.versions)} version(s)): it belongs to the previous documentation and dataset selection.")
        self.versions = []

    def _current_version(self):
        return self.versions[-1] if self.versions and self.generation else None

    def _version(self, n) -> dict:
        try:
            n = int(n)
        except (TypeError, ValueError) as exc:
            raise GateError("unknown version") from exc
        found = next((v for v in self.versions if v["n"] == n), None)
        if not found:
            raise GateError(f"Version v{n} is not in the history (the last {MAX_VERSIONS} versions are kept).")
        return found

    def restore_version(self, n):
        """Add an earlier version again as a new version. It is validated afresh and has no tests or approval."""
        with self.lock:
            if self.inflight:
                raise GateError("A generation is running. Wait for it to finish before restoring a version.")
            self._require(self.snapshot, "Choose a documentation source first.")
            old = self._version(n)
            current = self._current_version()
            if current and current["spec_hash"] == old["spec_hash"]:
                raise GateError(f"v{old['n']} is already the current connector.")
            rec = copy.deepcopy(old["generation"])
            label = rec["provenance"]["label"].split(" (restored from")[0]
            rec["provenance"] = {**rec["provenance"], "label": f"{label} (restored from v{old['n']})", "restored_from": old["n"]}
            self._apply(rec, self.pack())

    def diff_versions(self, a, b) -> dict:
        """What changed from version a to version b: the specification, structurally, and the generated code, line by line."""
        va, vb = self._version(a), self._version(b)
        code_a, code_b = va["code"] or "", vb["code"] or ""
        lines = list(difflib.unified_diff(code_a.splitlines(), code_b.splitlines(), f"v{va['n']}", f"v{vb['n']}", lineterm="", n=2))
        return {"a": va["n"], "b": vb["n"],
                "spec_changes": diff_specs(va["generation"]["spec"], vb["generation"]["spec"]),
                "code_available": {"a": bool(va["code"]), "b": bool(vb["code"])},
                "code_diff": lines[:MAX_DIFF_LINES], "code_diff_truncated": len(lines) > MAX_DIFF_LINES,
                "validation": {"a": va["validation_status"], "b": vb["validation_status"]}}

    def _versions_view(self) -> list[dict]:
        current = self._current_version()
        return [{"n": v["n"], "created_at": v["created_at"], "label": v["generation"]["provenance"]["label"],
                 "spec_hash": v["spec_hash"], "validation_status": v["validation_status"], "error_count": v["error_count"],
                 "restored_from": v["restored_from"], "runs": v["runs"], "approval": v["approval"],
                 "current": v is current} for v in reversed(self.versions)]

    # ---- step 4/5: test
    def set_credential(self, preset: str):
        self._require(self.profile, "Choose a documentation source first.")
        if preset not in self.presets:
            raise GateError("unknown credential preset")
        changed = preset != self.credential
        self.credential = preset
        self.credential_revision += changed
        self._note(f"Simulated credential set: {self.presets[preset]['label']}.")
        if changed and self.runs:
            self._note(f"{STALE_CREDENTIAL}: earlier test results are kept as history but no longer count.")
        if changed and self.approval:
            self.approval = None
            self._mark_approval("revoked", "the credential changed")
            self._note("Credential changed: preview approval revoked.")

    def apply_fix(self, fix: str):
        if fix == "grant_scopes":
            self.set_credential("full")
        elif fix != "clear_scenario":
            raise GateError("unknown fix")

    def test(self, scenario: str):
        self._require(self.code, "There is no validated connector to test. Resolve validation errors first.")
        report = run_test(self.code, profile=self.profile, spec_hash=self.spec_hash, datasets=self.datasets,
                          scenario=scenario, credential_scopes=self.presets[self.credential]["scopes"],
                          binding={"credential_preset": self.credential, "credential_revision": self.credential_revision,
                                   "origin": self._origin()})
        self.runs.append(report)
        current = self._current_version()
        if current:
            current["runs"].append({"run_id": report["run_id"], "scenario_label": report["scenario_label"], "passed": report["passed"]})
        if self.approval and not report["passed"]:
            self.approval = None
            self._mark_approval("revoked", "a later test run failed")
            self._note("A later test run failed: preview approval revoked.")
        self._note(f"Test run {report['run_id']} ({report['scenario_label']}): {'passed' if report['passed'] else 'FAILED'}.")
        return report

    def _origin(self) -> dict:
        p = self.generation["provenance"]
        return {k: p.get(k) for k in ("mode", "label", "attempt_id", "model_returned", "output_sha256")}

    # ---- step 6: eligibility and approval
    def eligibility(self) -> dict:
        reasons = []
        if not self.generation:
            reasons.append("No connector has been generated.")
        elif self.validation["status"] != "valid":
            reasons.append(f"Specification failed validation ({self.validation['error_count']} blocking issue(s)).")
        elif not self.runs:
            reasons.append("The connector has not been tested.")
        else:
            latest = self.runs[-1]
            if latest["spec_hash"] != self.spec_hash:
                reasons.append("The latest test ran on a different connector version.")
            elif latest["credential_revision"] != self.credential_revision:
                reasons.append(f"{STALE_CREDENTIAL}. The latest run used: "
                               f"{self.presets.get(latest['credential_preset'], {}).get('label', latest['credential_preset'])} (revision {latest['credential_revision']}; "
                               f"now revision {self.credential_revision}).")
            elif not latest["passed"]:
                failed = [c["label"] for c in latest["checks"] if c["required"] and not c["passed"]]
                reasons.append("The latest test run failed: " + "; ".join(failed))
        latest_id = self.runs[-1]["run_id"] if self.runs else None
        return {"eligible": not reasons, "reasons": reasons, "latest_run_id": latest_id,
                "spec_hash": self.spec_hash}

    def approve(self, approved_by: dict | None = None):
        el = self.eligibility()
        if not el["eligible"]:
            raise GateError("Preview approval blocked: " + " ".join(el["reasons"]))
        self.approval = {"spec_hash": self.spec_hash, "run_id": el["latest_run_id"],
                         "credential_revision": self.credential_revision, "origin": self._origin(), "approved_at": _now(),
                         "approved_by": approved_by}
        current = self._current_version()
        if current:
            current["approval"] = {"status": "approved", "approved_at": self.approval["approved_at"], "run_id": el["latest_run_id"],
                                   "approved_by": approved_by}
        who = f" by {approved_by['name']}" if approved_by and approved_by.get("name") else ""
        self._note(f"Approved{who} for simulated read-only preview: connector {self.spec_hash[:12]}, evidence run {el['latest_run_id']}.")
        return self.approval

    def _mark_approval(self, status, reason):
        current = self._current_version()
        if current and current["approval"]:
            current["approval"] = {**current["approval"], "status": status, "reason": reason}

    def _require(self, cond, msg):
        if not cond:
            raise GateError(msg)

    # ---- serialisation for the UI
    def view(self) -> dict:
        fixture, scenarios = (load_fixture(self.vendor) if self.vendor else (None, {}))
        pack = self.pack() if self.snapshot else []
        ui = (self.profile or {}).get("ui", {})
        lab_docs = ui.get("lab_docs") or [p["key"] for p in (self.profile or {}).get("pages", [])]
        removable = [{"id": c["id"], "heading": c["heading"]} for c in (self.snapshot or {}).get("chunks", [])
                     if c["doc"] in lab_docs and not any(x in c["id"] for x in ("error", "#4", "#5", "#2", "#request", "#response", "#types", "#errors", "#preamble"))]
        catalog = datasets_for(self.profile) if self.profile else {}
        return {
            "vendor": self.profile and {k: self.profile.get(k) for k in ("vendor", "display_name", "api_base_url", "secret_ref",
                                                                         "approved_read_endpoints", "denied_fields", "supplied_source")},
            "vendor_ui": {"scope_note": ui.get("scope_note", ""), "tagline": ui.get("tagline") or " and ".join(d["label"] for d in catalog.values()), "lab_presets": ui.get("lab_presets", []),
                          "page_titles": {p["key"]: p["title"] for p in (self.profile or {}).get("pages", []) if p.get("title")}},
            "vendors": list_vendors(),
            "source": self.source,
            "catalog": catalog,
            "datasets": self.datasets,
            "excluded": self.excluded,
            "removable_evidence": removable,
            "window": fixture and fixture["window"],
            "modes": {"example": bool(self.profile) and generate.has_example(self.profile), "providers": self._providers_view(pack)},
            "inflight": self.inflight,
            "generation_error": self.generation_error,
            "generation": self.generation,
            "repair": self._repair_view(),
            "spec_hash": self.spec_hash,
            "validation": self.validation,
            "code_available": bool(self.code),
            "code_lines": self.code.count("\n") if self.code else 0,
            "scenarios": {k: {"label": v["label"], "description": v["description"]} for k, v in scenarios.items()},
            "credential": self.credential,
            "credential_presets": self.presets,
            "credential_stale": bool(self.runs) and self.runs[-1]["credential_revision"] != self.credential_revision,
            "credential_revision": self.credential_revision,
            "stale_credential_message": STALE_CREDENTIAL,
            "runs": [{k: r.get(k) for k in ("run_id", "scenario_label", "passed", "spec_hash", "started_at", "credential_preset", "credential_revision")}
                     for r in self.runs],
            "latest_run": self.runs[-1] if self.runs else None,
            "eligibility": self.eligibility(),
            "approval": self.approval,
            "versions": self._versions_view(),
            "events": self.events,
        }
