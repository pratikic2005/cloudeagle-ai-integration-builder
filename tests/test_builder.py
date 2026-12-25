"""End-to-end and safeguard tests. Run: python -m unittest -v

All tests are offline: they use the captured docs snapshot, the example specification and the mock transport.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.state import GateError, Session
from builder.generate import example_spec
from builder.harness import load_fixture, run_test
from builder.render import RenderError, render
from builder.sources import SourceError, check_url_allowed, chunk_markdown, evidence_pack, load_snapshot, load_vendor
from builder.spec import spec_hash
from builder.validate import validate_spec

ROOT = Path(__file__).resolve().parent.parent
BOTH = ["users", "scheduled_events"]
PROFILE = load_vendor("calendly")
SNAP = load_snapshot("calendly")
EXAMPLE = json.loads((ROOT / "examples" / "calendly_example_spec.json").read_text(encoding="utf-8"))
SUPPLIED = "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer"


def validate(spec, requested=BOTH, excluded=()):
    return validate_spec(spec, profile=PROFILE, requested=requested, pack=evidence_pack(SNAP, list(excluded)))


def codes(report):
    return {f["code"] for f in report["findings"] if f["severity"] == "error"}


class SourceTests(unittest.TestCase):
    def test_allowlist(self):
        self.assertTrue(check_url_allowed(SUPPLIED, PROFILE["allowed_doc_hosts"]).startswith("https://developer.calendly.com/"))
        for bad in ["http://developer.calendly.com/x", "https://evil.example/x", "https://developer.calendly.com.evil.example/x",
                    "https://user:pw@developer.calendly.com/x", "https://developer.calendly.com:8443/x", "file:///etc/passwd"]:
            with self.assertRaises(SourceError, msg=bad):
                check_url_allowed(bad, PROFILE["allowed_doc_hosts"])

    def test_chunker_keeps_last_type_and_drops_examples(self):
        md = "> nav\n# Title\nGET https://x/y\n## Types\n### A\n- `a`\n### B\n- `b`\n## Examples\n```python\nimport os\n```\n"
        ids = [c["id"] for c in chunk_markdown("d", "u", md)]
        self.assertIn("d#b", ids)
        self.assertFalse(any("import os" in c["text"] for c in chunk_markdown("d", "u", md)))

    def test_snapshot_has_provenance(self):
        self.assertEqual(len(SNAP["pages"]), 8)
        for p in SNAP["pages"]:
            self.assertEqual(len(p["sha256"]), 64)
            self.assertTrue(p["url"].startswith("https://developer.calendly.com/"))


class ValidatorTests(unittest.TestCase):
    def test_example_spec_valid(self):
        self.assertEqual(validate(EXAMPLE)["status"], "valid")

    def test_removed_evidence_blocks(self):
        r = validate(EXAMPLE, excluded=["memberships#organizationmembershipuser"])
        self.assertEqual(r["status"], "blocked")
        self.assertIn("EVIDENCE_NOT_PROVIDED", codes(r))
        self.assertIn("REQUIRED_MAPPING_MISSING", codes(r))

    def test_abstention_is_blocking(self):
        spec = copy.deepcopy(EXAMPLE)
        users = spec["datasets"][0]
        users["fields"] = [f for f in users["fields"] if f["output"] not in ("name", "email")]
        spec["unresolved"] = [{"requirement": "users.email and users.name", "dataset": "users",
                               "reason": "OrganizationMembershipUser type not in docs", "blocking": True}]
        r = validate(spec)
        self.assertEqual(r["status"], "blocked")
        self.assertEqual(codes(r), {"UNRESOLVED"})

    def test_write_endpoint_and_unapproved_path_rejected(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][0]["method"] = "DELETE"
        self.assertIn("SCHEMA", codes(validate(spec)))
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][0]["path"] = "/activity_log_entries"
        self.assertIn("POLICY_ENDPOINT", codes(validate(spec)))

    def test_fabricated_field_and_wrong_page_evidence_rejected(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][0]["fields"][0]["source"] = "user.last_login_at"
        self.assertIn("UNSUPPORTED_CLAIM", codes(validate(spec)))
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][0]["fields"][2]["evidence"] = ["me#user"]  # email from /users/me page, not memberships
        self.assertIn("EVIDENCE_WRONG_PAGE", codes(validate(spec)))

    def test_denied_field_and_unscoped_usage_rejected(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][1]["fields"].append({"output": "created_at", "source": "meeting_notes_plain", "evidence": ["events#event"]})
        self.assertIn("POLICY_DENIED_FIELD", codes(validate(spec)))
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][1]["query"] = [q for q in spec["datasets"][1]["query"] if q["param"] != "organization"]
        self.assertIn("SCOPE_OF_RECORDS", codes(validate(spec)))

    def test_dataset_selection_changes_result(self):
        self.assertIn("NOT_REQUESTED", codes(validate(EXAMPLE, requested=["users"])))
        only_users = example_spec(PROFILE, ["users"])["spec"]
        self.assertEqual(validate(only_users, requested=["users"])["status"], "valid")
        self.assertNotIn("scheduled_events:read", only_users["auth"]["required_scopes"])

    def test_model_text_cannot_inject_code(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][0]["access_note"] = 'x"""\nimport os; os.system("calc")\n"""'
        code = render(spec, PROFILE, validate(spec))
        import ast
        fn = next(n for n in ast.walk(ast.parse(code)) if isinstance(n, ast.FunctionDef) and n.name == "fetch_users")
        self.assertIn("os.system", ast.get_docstring(fn))  # the text survives only as inert docstring content
        self.assertFalse(any(isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "system" for n in ast.walk(fn)))
        spec["datasets"][0]["query"][0]["value"] = "x'); import os; ('"
        self.assertIn("POLICY", codes(validate(spec)))

    def test_displayed_scopes_must_cover_every_call(self):
        for scope in ("users:read", "organizations:read", "scheduled_events:read"):  # users:read is only used by context
            spec = copy.deepcopy(EXAMPLE)
            spec["auth"]["required_scopes"].remove(scope)
            self.assertIn("SCOPE_MISSING", codes(validate(spec)), scope)
        spec = copy.deepcopy(EXAMPLE)
        spec["context"][0]["required_scope"] = None
        self.assertIn("SCOPE_MISMATCH", codes(validate(spec)))

    def test_reviewed_scopes_match_docs_and_mock(self):
        catalog = next(c["text"] for c in SNAP["chunks"] if c["id"] == "scopes#scope-catalog")
        routes = json.loads((ROOT / "fixtures/calendly/synthetic_org.json").read_text(encoding="utf-8"))["routes"]
        self.assertEqual(set(PROFILE["endpoint_scopes"]), set(PROFILE["approved_read_endpoints"]))
        for endpoint, scope in PROFILE["endpoint_scopes"].items():
            row = next(line for line in catalog.splitlines() if f"`{endpoint}`" in line)
            self.assertIn(f"`{scope}`", row)
            self.assertEqual(routes[endpoint]["scope"], scope)

    def test_duplicate_definitions_rejected(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"].append(copy.deepcopy(spec["datasets"][0]))
        self.assertIn("DUPLICATE", codes(validate(spec)))

    def test_render_refuses_invalid(self):
        with self.assertRaises(RenderError):
            render(EXAMPLE, PROFILE, {"status": "blocked"})

    def test_render_deterministic(self):
        v = validate(EXAMPLE)
        self.assertEqual(render(EXAMPLE, PROFILE, v), render(copy.deepcopy(EXAMPLE), PROFILE, v))


class GeneratedClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = render(EXAMPLE, PROFILE, validate(EXAMPLE))
        cls.h = spec_hash(EXAMPLE)

    def run_scenario(self, scenario, scopes=None):
        return run_test(self.code, profile=PROFILE, spec_hash=self.h, datasets=BOTH, scenario=scenario,
                        credential_scopes=scopes, persist=False)

    def test_success_counts_match_fixture_across_pages(self):
        r = self.run_scenario("success")
        self.assertTrue(r["passed"], r["checks"])
        self.assertEqual(r["dataset_results"]["users"]["record_count"], 5)
        self.assertEqual(r["dataset_results"]["scheduled_events"]["record_count"], 7)  # 8 in fixture, 1 outside window
        self.assertEqual(r["dataset_results"]["users"]["pages"], 2)
        self.assertEqual(r["dataset_results"]["scheduled_events"]["pages"], 2)
        self.assertEqual(r["request_count"], 5)
        self.assertTrue(all(q["method"] == "GET" for q in r["requests"]))

    def test_rate_limit_retried_within_budget(self):
        r = self.run_scenario("rate_limit_once")
        self.assertTrue(r["passed"])
        self.assertEqual([(x["status"], x["attempt"], x["wait_s"]) for x in r["retries"]], [(429, 1, 2.0)])

    def test_persistent_rate_limit_partial_and_blocked(self):
        r = self.run_scenario("rate_limit_persistent")
        self.assertFalse(r["passed"])
        ev = r["dataset_results"]["scheduled_events"]
        self.assertEqual((ev["status"], ev["record_count"]), ("partial", 4))
        self.assertEqual(len(r["retries"]), 3)
        self.assertEqual(r["diagnosis"]["title"], "Rate limit persisted beyond the retry budget")

    def test_denied_access_diagnosed(self):
        r = self.run_scenario("success", scopes=["users:read", "organizations:read"])
        self.assertFalse(r["passed"])
        self.assertEqual(r["dataset_results"]["scheduled_events"]["status"], "failed")
        self.assertEqual(r["dataset_results"]["users"]["status"], "ok")
        self.assertEqual(r["diagnosis"]["fix"], "grant_scopes")
        self.assertIn("scheduled_events:read", r["diagnosis"]["cause"])

    def test_missing_required_data_detected(self):
        r = self.run_scenario("missing_field")
        self.assertFalse(r["passed"])
        self.assertEqual(r["dataset_results"]["users"]["invalid_records"], [{"index": 3, "missing": ["email"]}])

    def failed(self, report):
        return {c["id"] for c in report["checks"] if not c["passed"]}

    def test_every_expected_record_matches_exactly(self):
        r = self.run_scenario("success")
        fx = json.loads((ROOT / "fixtures/calendly/synthetic_org.json").read_text(encoding="utf-8"))["expected"]
        for name in BOTH:
            got = r["sample_records"][name]
            self.assertEqual(len({x[fx["identity"][name]] for x in got}), fx[name])
            self.assertEqual(got, [{k: v for k, v in e.items() if k in got[0]} for e in fx["records"][name]])

    def test_duplicate_row_with_matching_count_fails(self):
        r = self.run_scenario("duplicate_row")
        self.assertEqual(r["dataset_results"]["scheduled_events"]["record_count"], 7)
        self.assertEqual(self.failed(r), {"scheduled_events_exact"})
        self.assertIn("duplicate", r["diagnosis"]["cause"])

    def test_wrong_but_populated_mappings_fail(self):
        cases = [(0, "name", "user.slug"), (0, "membership_created_at", "user.created_at"), (0, "user_uri", "uri"),
                 (1, "invitees_active", "invitees_counter.total"), (1, "end_time", "start_time")]
        for ds, output, source in cases:
            spec = copy.deepcopy(EXAMPLE)
            field = next(f for f in spec["datasets"][ds]["fields"] if f["output"] == output)
            field["source"] = source
            field["evidence"] = ["memberships#organizationmembership", "memberships#organizationmembershipuser"] if ds == 0 else \
                ["events#event", "events#eventinviteescounter"]
            report = validate(spec)
            self.assertEqual(report["status"], "valid", (output, report["findings"]))  # documented, so only the run can catch it
            r = run_test(render(spec, PROFILE, report), profile=PROFILE, spec_hash="x", datasets=BOTH, scenario="success", persist=False)
            self.assertEqual(self.failed(r), {f"{BOTH[ds]}_exact"}, output)

    def test_record_outside_window_fails(self):
        spec = copy.deepcopy(EXAMPLE)
        spec["datasets"][1]["query"][1]["param"] = "max_start_time"  # window start sent under the wrong name
        spec["datasets"][1]["query"][2]["param"] = "min_start_time"
        r = run_test(render(spec, PROFILE, validate(spec)), profile=PROFILE, spec_hash="x", datasets=BOTH, scenario="success", persist=False)
        self.assertIn("scheduled_events_exact", self.failed(r))
        code = self.code.replace("'min_start_time': ctx['window_start'], ", "")
        r = run_test(code, profile=PROFILE, spec_hash="x", datasets=BOTH, scenario="success", persist=False)
        self.assertIn("outside the time window: SYNTHEVT0001", r["diagnosis"]["cause"])

    def test_client_scopes_checked_against_calls_made(self):
        code = self.code.replace("REQUIRED_SCOPES = ['users:read', ", "REQUIRED_SCOPES = [")
        self.assertNotEqual(code, self.code)
        r = run_test(code, profile=PROFILE, spec_hash="x", datasets=BOTH, scenario="success", persist=False)
        self.assertEqual(self.failed(r), {"scopes_cover"})

    def test_timeout_keeps_earlier_page_and_is_actionable(self):
        r = self.run_scenario("timeout")
        self.assertFalse(r["passed"])
        self.assertNotIn("crash", r)
        ev = r["dataset_results"]["scheduled_events"]
        self.assertEqual((ev["status"], ev["record_count"], ev["pages"], ev["error"]["kind"]), ("partial", 4, 1, "timeout"))
        self.assertEqual(len(r["retries"]), 3)
        self.assertIn("retest", r["diagnosis"]["action"])

    def run_injected(self, inject):
        fx, _ = load_fixture("calendly")
        with mock.patch("builder.harness.load_fixture", return_value=(fx, {"x": {"label": "x", "description": "", "inject": [inject]}})):
            return self.run_scenario("x")

    def test_unexpected_shapes_keep_earlier_page(self):
        page = {"collection": [], "pagination": {"next_page_token": None}}
        bodies = ["[]", "null", "not json", "{}", '{"collection": null}', '{"collection": [1], "pagination": {"next_page_token": null}}',
                  '{"collection": []}', '{"collection": [], "pagination": null}', json.dumps({**page, "pagination": {"next_page_token": 5}}),
                  json.dumps({**page, "pagination": {"next_page_token": "p2"}})]
        for body in bodies:
            r = self.run_injected({"route": "GET /scheduled_events", "calls": "from:2", "status": 200, "raw_body": body})
            self.assertNotIn("crash", r, body)
            ev = r["dataset_results"]["scheduled_events"]
            self.assertEqual((r["passed"], ev["status"], ev["record_count"], ev["error"]["kind"]), (False, "partial", 4, "bad_response"), body)
            self.assertEqual(r["diagnosis"]["title"], "The vendor API returned an unexpected response shape")

    def test_failure_during_context_call(self):
        for inject, kind in (({"raise": "connection"}, "transport_error"), ({"status": 200, "raw_body": "[]"}, "bad_response")):
            r = self.run_injected({"route": "GET /users/me", "calls": "from:1", **inject})
            self.assertNotIn("crash", r)
            self.assertEqual(r["context_error"]["kind"], kind)
            self.assertFalse(r["passed"])

    def test_no_secret_or_email_in_logs(self):
        for sc in ("success", "rate_limit_persistent"):
            r = self.run_scenario(sc)
            logs = "\n".join(r["logs"])
            self.assertNotIn("synthetic-token", logs)
            self.assertNotIn("@example.test", logs)
            self.assertNotIn("SYNTHETIC NOTE", json.dumps(r["sample_records"]))


class GateTests(unittest.TestCase):
    def setUp(self):
        self.s = Session()
        self.s.set_source(SUPPLIED, "captured")
        self.s.generate("example")

    def test_preview_gate_blocks_until_retest_passes(self):
        with self.assertRaises(GateError):
            self.s.approve()  # untested
        self.s.set_credential("missing_events_scope")
        self.s.test("success")
        with self.assertRaises(GateError):
            self.s.approve()  # failed run: enforced by application logic, not the UI
        self.s.apply_fix("grant_scopes")
        self.s.test("success")
        self.assertTrue(self.s.eligibility()["eligible"])
        self.assertEqual(self.s.approve()["run_id"], self.s.runs[-1]["run_id"])

    def test_connector_change_invalidates_results_and_approval(self):
        self.s.test("success")
        self.s.approve()
        self.s.set_inputs(["users"], [])
        self.assertIsNone(self.s.approval)
        self.assertEqual(self.s.runs, [])
        self.assertIsNone(self.s.generation)
        self.s.generate("example")
        self.assertFalse(self.s.eligibility()["eligible"])

    def test_credential_change_requires_retest(self):
        """Regression: a pass with the admin token must not count after the token changes."""
        first = self.s.test("success")
        self.assertTrue(first["passed"])
        self.s.approve()
        self.s.set_credential("missing_events_scope")  # no rerun yet
        el = self.s.eligibility()
        self.assertFalse(el["eligible"])
        self.assertIn("Credentials changed — retest required", el["reasons"][0])
        self.assertIsNone(self.s.approval)
        self.assertTrue(self.s.view()["credential_stale"])
        self.assertEqual(self.s.runs[0]["run_id"], first["run_id"])  # history preserved
        with self.assertRaises(GateError):
            self.s.approve()
        failed = self.s.test("success")  # retest with the reduced token fails
        self.assertFalse(failed["passed"])
        self.assertFalse(self.s.view()["credential_stale"])
        with self.assertRaises(GateError):
            self.s.approve()
        self.s.set_credential("full")  # restore admin token: the failed run is now stale too
        self.assertFalse(self.s.eligibility()["eligible"])
        self.assertTrue(self.s.test("success")["passed"])
        self.assertTrue(self.s.eligibility()["eligible"])
        self.assertEqual(self.s.approve()["run_id"], self.s.runs[-1]["run_id"])
        self.assertEqual([r["passed"] for r in self.s.runs], [True, False, True])

    def test_credential_round_trip_without_testing_requires_retest(self):
        """Regression: switching away and back restores the same token but not the old evidence."""
        first = self.s.test("success")
        self.s.approve()
        self.s.set_credential("full")  # selecting the current token again is not a change
        self.assertTrue(self.s.eligibility()["eligible"])
        self.assertIsNotNone(self.s.approval)
        self.s.set_credential("missing_events_scope")
        self.s.set_credential("full")
        self.assertIsNone(self.s.approval)
        self.assertTrue(self.s.view()["credential_stale"])
        with self.assertRaises(GateError):
            self.s.approve()
        self.assertEqual(self.s.runs[0]["run_id"], first["run_id"])
        self.s.test("success")
        self.assertEqual(self.s.approve()["credential_revision"], self.s.credential_revision)

    def test_regenerating_the_same_specification_discards_old_evidence(self):
        self.s.test("success")
        self.s.approve()
        self.s.generate("example")
        self.assertEqual((self.s.runs, self.s.approval), ([], None))

    def test_later_failure_revokes_approval(self):
        self.s.test("success")
        self.s.approve()
        self.s.test("rate_limit_persistent")
        self.assertIsNone(self.s.approval)

    def test_blocked_spec_cannot_be_tested(self):
        self.s.set_inputs(BOTH, ["memberships#organizationmembershipuser"])
        self.s.generate("example")
        self.assertEqual(self.s.validation["status"], "blocked")
        with self.assertRaises(GateError):
            self.s.test("success")

    def test_replay_requires_matching_inputs(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("builder.generate.GENERATIONS", Path(d)):
            with self.assertRaises(GateError):
                self.s.generate("replay")


if __name__ == "__main__":
    unittest.main()
