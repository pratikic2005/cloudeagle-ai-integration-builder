"""OpenRouter / Nemotron adapter and provider selection, tested offline with SYNTHETIC responses.

Nothing here contacts OpenRouter. The "model output" is the hand-authored example wrapped in a fake API envelope and
saved only to temporary folders, so it can never appear in the app as real model output.
"""
from __future__ import annotations

import io
import json
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app.state import GateError, Session
from builder import generate, providers
from builder.providers import gemini, openrouter
from builder.providers.common import ProviderError
from builder.sources import evidence_pack
from builder.sources import load_vendor as _load_vendor
from builder.spec import spec_schema

SPEC_SCHEMA = spec_schema(_load_vendor("calendly"))
from tests.test_gemini import BOTH, PROFILE, SNAP, SUPPLIED, Base, FakeHTTP, envelope, example_text, http_error
from tests.test_repair import broken_spec, fixed_spec, gemini_origin

KEY = "sk-or-v1-synthetic-key-0000"
OR_READY = {"OPENROUTER_API_KEY": KEY}
FREE = "nvidia/nemotron-3.5-super-vl:free"


def or_envelope(text, finish="stop", **extra):
    body = {"id": "gen-synthetic", "model": FREE,
            "choices": [{"message": {"role": "assistant", "content": text, "reasoning": "thinking"}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 60, "total_tokens": 160, "cost": 0,
                      "completion_tokens_details": {"reasoning_tokens": 45}}, **extra}
    return json.dumps(body).encode()


class OpenRouterBase(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict("os.environ", {**OR_READY, "OPENROUTER_ALLOW_PAID": ""})
        p.start()
        self.addCleanup(p.stop)

    def openrouter(self, result):
        fake = FakeHTTP(result)
        p = mock.patch.object(openrouter.generate, "__kwdefaults__", {**openrouter.generate.__kwdefaults__, "opener": fake})
        p.start()
        self.addCleanup(p.stop)
        return fake


class GateTests(OpenRouterBase):
    def test_gate_states(self):
        with mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}):
            self.assertEqual(openrouter.status()["code"], "missing_key")
        self.assertEqual((openrouter.status()["code"], openrouter.status()["ready"]), ("ready", True))
        self.assertNotIn(KEY, json.dumps(openrouter.status()))

    def test_only_free_models_are_allowed_unless_charges_are_accepted_on_purpose(self):
        with mock.patch.object(openrouter, "MODEL", "nvidia/nemotron-3-super-120b-a12b"):
            gate = openrouter.status()
            self.assertEqual((gate["ready"], gate["code"]), (False, "paid_model_blocked"))
            with mock.patch.dict("os.environ", {"OPENROUTER_ALLOW_PAID": "1"}):
                self.assertTrue(openrouter.status()["ready"])

    def test_nothing_is_sent_when_the_gate_is_closed(self):
        fake = self.openrouter(or_envelope(example_text()))
        for values, patch_model in (({"OPENROUTER_API_KEY": ""}, None), ({}, "paid/model")):
            with mock.patch.dict("os.environ", values), \
                    (mock.patch.object(openrouter, "MODEL", patch_model) if patch_model else mock.patch.object(openrouter, "MODEL", FREE)):
                s = self.session()
                with self.assertRaises(GateError):
                    s.generate("live", "openrouter")
        self.assertEqual((fake.requests, list(self.dir.iterdir())), ([], []))


class RequestTests(OpenRouterBase):
    def test_request_is_strict_structured_bounded_and_key_is_header_only(self):
        fake = self.openrouter(or_envelope(example_text()))
        self.session().generate("live", "openrouter")
        (req,) = fake.requests
        body = json.loads(req.data)
        self.assertEqual(req.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(req.get_header("Authorization"), f"Bearer {KEY}")
        self.assertNotIn(KEY, req.full_url + req.data.decode())
        self.assertEqual((body["model"], body["temperature"], body["max_tokens"]), (FREE, 0, 32768))
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        fmt = body["response_format"]["json_schema"]
        self.assertEqual((body["response_format"]["type"], fmt["strict"]), ("json_schema", True))
        self.assertTrue(body["provider"]["require_parameters"])  # never routed to a host that would ignore the schema
        blob = req.data.decode()
        for secret in ("synthetic-token", "CALENDLY_TOKEN", "example.test"):
            self.assertNotIn(secret, blob)
        self.assertIn('trust=\\"untrusted\\"', blob)
        self.assertNotIn("X-title", {k.lower().capitalize() for k in req.headers})  # no project name leaves the machine

    def test_schema_is_reduced_to_the_strict_subset(self):
        schema = {"type": "object", "title": "t", "properties": {"x": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 3,
                                                                       "format": "x", "description": "d"}}, "required": ["x"], "additionalProperties": False}
        out = openrouter.provider_schema(schema)
        self.assertEqual(out["properties"]["x"], {"type": "array", "items": {"type": "string"}, "description": "d"})
        self.assertNotIn("title", out)
        self.assertEqual(openrouter.provider_schema(SPEC_SCHEMA), SPEC_SCHEMA)  # the real schema already fits

    def test_adapter_is_vendor_independent(self):
        source = Path(openrouter.__file__).read_text(encoding="utf-8").lower()
        for word in ("calendly", "scheduled_events", "organization_uri"):
            self.assertNotIn(word, source)


class ResponseTests(OpenRouterBase):
    def test_success_is_saved_exactly_with_normalised_usage_and_cost(self):
        raw = or_envelope(example_text())
        self.openrouter(raw)
        s = self.session()
        s.generate("live", "openrouter")
        prov = s.generation["provenance"]
        folder = self.dir / prov["attempt_id"]
        self.assertEqual((folder / "raw_response.json").read_bytes(), raw)
        self.assertEqual((folder / "output.txt").read_text(encoding="utf-8"), example_text())
        self.assertEqual((prov["mode"], prov["provider_id"], prov["provider_label"], prov["label"], prov["model_returned"]),
                         ("live", "openrouter", "Nemotron", "Live Nemotron", FREE))
        usage = prov["usage"]
        self.assertEqual((usage["promptTokenCount"], usage["candidatesTokenCount"], usage["thoughtsTokenCount"], usage["cost"]), (100, 15, 45, 0))
        self.assertIn("Free model", prov["tier"])
        self.assertEqual((s.validation["status"], s.test("success")["passed"]), ("valid", True))
        for path in folder.iterdir():
            self.assertNotIn(KEY.encode(), path.read_bytes(), path.name)

    def test_a_key_echoed_by_the_provider_is_scrubbed_before_saving(self):
        self.openrouter(or_envelope(example_text(), note=f"your key is {KEY}"))
        s = self.session()
        s.generate("live", "openrouter")
        for path in (self.dir / s.generation["provenance"]["attempt_id"]).iterdir():
            self.assertNotIn(KEY.encode(), path.read_bytes())

    def test_every_failure_is_specific_saved_and_never_retried(self):
        cases = [
            (http_error(401, "bad key"), "invalid_key"), (http_error(402, "credits"), "billing_required"),
            (http_error(403, "no"), "access_denied"), (http_error(404, "no endpoints"), "model_unavailable"),
            (http_error(408, "slow"), "timeout"), (http_error(429, "limit"), "quota_exhausted"), (http_error(400, "schema"), "request_rejected"),
            (http_error(502, "bad gateway"), "provider_unavailable"), (http_error(503, "busy"), "provider_unavailable"),
            (OSError("no route"), "network_error"), (TimeoutError("t"), "timeout"),
            (b"not json", "malformed_response"), (b"[1]", "malformed_response"), (json.dumps({"choices": []}).encode(), "malformed_response"),
            (or_envelope(example_text(), finish="length"), "truncated"), (or_envelope(example_text(), finish="content_filter"), "blocked"),
            (or_envelope(""), "blocked"), (or_envelope("[1,2]"), "malformed_output"),
            (json.dumps({"error": {"code": 503, "message": "upstream"}}).encode(), "provider_unavailable"),
        ]
        for result, code in cases:
            with self.subTest(code=code, result=str(result)[:40]):
                fake = self.openrouter(result)
                s = self.session()
                with self.assertRaises(GateError):
                    s.generate("live", "openrouter")
                self.assertEqual(s.generation_error["code"], code)
                self.assertTrue(s.generation_error["action"])
                self.assertEqual(len(fake.requests), 1)
                saved = json.loads((self.dir / s.generation_error["attempt_id"] / "attempt.json").read_text(encoding="utf-8"))
                self.assertEqual((saved["status"], saved["error"]["code"]), ("failed", code))
                self.assertIsNone(s.inflight)

    def test_the_503_message_says_it_is_temporary_and_on_the_hosts_side(self):
        err = openrouter._http_error(503, b"{}", 1.0)
        for phrase in ("overloaded", "temporary", "not caused by your key", "wait a few minutes", "Nothing was retried"):
            self.assertIn(phrase, err.action)

    def test_redirects_are_refused(self):
        opener = openrouter._NoRedirect()
        self.assertIsNone(opener.redirect_request(None, None, 302, "Found", {}, "https://evil.invalid"))


class DeadlineTests(OpenRouterBase):
    def test_a_request_held_open_past_the_deadline_is_abandoned_not_waited_for(self):
        import threading
        import time
        release = threading.Event()

        def hold_open(req, timeout):  # what keep-alive bytes do: the socket never times out, the answer never comes
            release.wait(5)
            return io.BytesIO(or_envelope(example_text()))

        self.addCleanup(release.set)
        started = time.perf_counter()
        with self.assertRaises(ProviderError) as ctx:
            openrouter.generate("i", ["p"], {"type": "object"}, opener=hold_open, timeout=0.3)
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertLess(time.perf_counter() - started, 2)
        self.assertIn("Nothing was retried", ctx.exception.action)

    def test_a_prompt_answer_is_unaffected(self):
        result = openrouter.generate("i", ["p"], {"type": "object"}, opener=lambda req, timeout: io.BytesIO(or_envelope("{}")), timeout=5)
        self.assertEqual(result.text, "{}")

    def test_errors_from_the_worker_keep_their_type_and_detail(self):
        def refuse(req, timeout):
            raise http_error(429, "slow down")
        with self.assertRaises(ProviderError) as ctx:
            openrouter.generate("i", ["p"], {"type": "object"}, opener=refuse, timeout=5)
        self.assertEqual((ctx.exception.code, ctx.exception.http_status), ("quota_exhausted", 429))


class ProviderSelectionTests(OpenRouterBase):
    def test_each_provider_has_its_own_fingerprint_and_replay(self):
        pack = evidence_pack(SNAP)
        self.assertNotEqual(generate.fingerprint(PROFILE, BOTH, pack, gemini), generate.fingerprint(PROFILE, BOTH, pack, openrouter))
        self.openrouter(or_envelope(example_text()))
        self.session().generate("live", "openrouter")
        fresh = self.session()
        view = {row["id"]: row for row in fresh.view()["modes"]["providers"]}
        self.assertIsNotNone(view["openrouter"]["replay"])
        self.assertIsNone(view["gemini"]["replay"])  # a Nemotron output is never offered as a Gemini replay
        fresh.generate("replay", "openrouter")
        self.assertEqual((fresh.generation["provenance"]["label"], fresh.generation["provenance"]["mode"]), ("Saved Nemotron replay", "replay"))
        with self.assertRaisesRegex(GateError, "No saved Gemini output"):
            fresh.generate("replay", "gemini")

    def test_unknown_providers_are_refused_and_the_default_is_gemini(self):
        fake = self.openrouter(or_envelope(example_text()))
        s = self.session()
        with self.assertRaisesRegex(GateError, "unknown provider"):
            s.generate("live", "nope")
        self.assertEqual((providers.DEFAULT, fake.requests), ("gemini", []))

    def test_the_state_lists_every_provider_with_its_model_and_readiness(self):
        rows = {r["id"]: r for r in self.session().view()["modes"]["providers"]}
        self.assertEqual(set(rows), {"gemini", "openrouter"})
        self.assertEqual((rows["openrouter"]["ready"], rows["openrouter"]["model"], rows["openrouter"]["label"]), (True, FREE, "Nemotron"))
        self.assertTrue(rows["openrouter"]["tier_note"])

    def test_a_gemini_output_can_be_fixed_by_nemotron_and_the_fix_replays_only_for_nemotron(self):
        fake = self.openrouter(or_envelope(json.dumps(fixed_spec())))
        s = Session()
        s.set_source(SUPPLIED, "captured")
        s._apply({"spec": broken_spec(), "provenance": gemini_origin()}, s.pack())
        options = {o["provider"]: o for o in s.view()["repair"]["options"]}
        self.assertEqual(set(options), {"gemini", "openrouter"})
        s.generate("repair", "openrouter")
        (req,) = fake.requests
        self.assertIn("Chunks that contain `resource`: me#200", req.data.decode())
        prov = s.generation["provenance"]
        self.assertEqual((s.validation["status"], prov["label"], prov["provider_id"], prov["repair"]["round"]), ("valid", "Live Nemotron, fix 1", "openrouter", 1))
        again = Session()
        again.set_source(SUPPLIED, "captured")
        again._apply({"spec": broken_spec(), "provenance": gemini_origin()}, again.pack())
        offered = {o["provider"]: o["replay"] for o in again.view()["repair"]["options"]}
        self.assertIsNotNone(offered["openrouter"])
        self.assertIsNone(offered["gemini"])
        again.generate("repair_replay", "openrouter")
        self.assertEqual((again.validation["status"], again.generation["provenance"]["label"]), ("valid", "Saved Nemotron fix 1 (replay)"))


class QuotaTests(OpenRouterBase):
    """The server-wide cap must follow the provider that is actually called, not a fixed one."""

    def test_a_nemotron_call_counts_even_when_gemini_is_not_configured(self):
        from app.limits import LiveQuota
        self.openrouter(or_envelope(json.dumps(broken_spec())))
        quota = LiveQuota(1)
        with mock.patch.object(gemini, "status", return_value={"ready": False, "code": "missing_key", "message": "m", "action": "a"}):
            first, second = Session(quota=quota), Session(quota=quota)
            for s in (first, second):
                s.set_source(SUPPLIED, "captured")
            first.generate("live", "openrouter")
            with self.assertRaisesRegex(GateError, "per hour"):
                second.generate("live", "openrouter")

    def test_a_call_to_an_unconfigured_provider_costs_no_quota_even_if_another_is_ready(self):
        from app.limits import LiveQuota
        fake = self.openrouter(or_envelope(example_text()))
        quota = LiveQuota(1)
        s = Session(quota=quota)
        s.set_source(SUPPLIED, "captured")
        with mock.patch.dict("os.environ", {"OPENROUTER_API_KEY": ""}):  # Gemini stays ready
            with self.assertRaises(GateError):
                s.generate("live", "openrouter")
        self.assertEqual((quota.snapshot()["used"], fake.requests), (0, []))


class CheckModelTests(OpenRouterBase):
    def test_check_model_is_read_only_and_reports_free_tier_and_structured_output(self):
        key_body = json.dumps({"data": {"is_free_tier": True, "usage": 0}}).encode()
        models = json.dumps({"data": [{"id": FREE, "context_length": 1000000, "supported_parameters": ["structured_outputs", "response_format"]}]}).encode()
        fake = FakeHTTP(lambda n: [key_body, models][n - 1])
        info = openrouter.check_model(opener=fake)
        self.assertEqual((info["listed"], info["free"], info["structured_outputs"], info["key_is_free_tier"]), (True, True, True, True))
        self.assertEqual([r.get_method() for r in fake.requests], ["GET", "GET"])  # nothing generated
        self.assertNotIn(KEY, "".join(r.full_url for r in fake.requests))


if __name__ == "__main__":
    unittest.main()
