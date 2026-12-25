"""Gemini adapter, gate, artifacts and replay, tested offline with SYNTHETIC provider responses.

Nothing here contacts Google. The "model output" is the hand-authored example wrapped in a fake API envelope, saved only
to temporary directories, so it can never appear in the app as Gemini output.
"""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from app import server
from app.state import GateError, Session
from builder import generate
from builder.providers import gemini
from builder.sources import evidence_pack, load_snapshot, load_vendor
from builder.sources import load_vendor as _load_vendor
from builder.spec import spec_schema

SPEC_SCHEMA = spec_schema(_load_vendor("calendly"))
from evals import run_evals

KEY = "synthetic-gemini-key-WXYZ"
READY = {"GEMINI_API_KEY": KEY, "GEMINI_FREE_TIER_CONFIRMED": "WXYZ"}
BOTH = ["users", "scheduled_events"]
PROFILE, SNAP = load_vendor("calendly"), load_snapshot("calendly")
SUPPLIED = "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer"


def env(**values):
    blank = {"GEMINI_API_KEY": "", "GEMINI_FREE_TIER_CONFIRMED": "", "GOOGLE_API_KEY": "", "OPENROUTER_API_KEY": ""}
    return mock.patch.dict("os.environ", {**blank, **values})


def envelope(text, finish="STOP", **extra):
    return json.dumps({"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": text}]}, "finishReason": finish}],
                       "modelVersion": "gemini-3.1-flash-lite", "responseId": "synthetic-1",
                       "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}, **extra}).encode()


def example_text(datasets=BOTH):
    return json.dumps(generate.example_spec(PROFILE, datasets)["spec"])


class FakeHTTP:
    """Stands in for urllib: records requests, returns bytes or raises."""

    def __init__(self, result):
        self.result, self.requests = result, []

    def __call__(self, req, timeout):
        self.requests.append(req)
        result = self.result(len(self.requests)) if callable(self.result) else self.result
        if isinstance(result, BaseException):
            raise result
        return io.BytesIO(result)


def http_error(code, message="", status=""):
    body = json.dumps({"error": {"code": code, "message": message, "status": status}}).encode()
    return urllib.error.HTTPError("https://example.invalid", code, "x", {}, io.BytesIO(body))


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(generate, "GENERATIONS", self.dir), env(**READY)):
            p.start()
            self.addCleanup(p.stop)

    def provider(self, result):
        fake = FakeHTTP(result)
        p = mock.patch.object(gemini.generate, "__kwdefaults__", {**gemini.generate.__kwdefaults__, "opener": fake})
        p.start()
        self.addCleanup(p.stop)
        return fake

    def session(self):
        s = Session()
        s.set_source(SUPPLIED, "captured")
        return s


class GateTests(Base):
    def test_gate_states(self):
        for values, code in (({}, "missing_key"), ({"GOOGLE_API_KEY": KEY}, "missing_key"), ({"GEMINI_API_KEY": KEY}, "tier_unconfirmed"),
                             ({"GEMINI_API_KEY": KEY, "GEMINI_FREE_TIER_CONFIRMED": "yes"}, "tier_confirmation_mismatch"), (READY, "ready")):
            with env(**values):
                st = gemini.status()
                self.assertEqual((st["code"], st["ready"]), (code, code == "ready"))
                self.assertNotIn(KEY, json.dumps(st))

    def test_no_request_is_sent_when_not_ready(self):
        fake = self.provider(envelope(example_text()))
        for values in ({}, {"GEMINI_API_KEY": KEY}):
            with env(**values), self.assertRaises(GateError):
                self.session().generate("live")
        self.assertEqual(fake.requests, [])
        self.assertEqual(list(self.dir.iterdir()), [])


class RequestTests(Base):
    def test_request_is_bounded_toolless_and_key_is_header_only(self):
        fake = self.provider(envelope(example_text()))
        self.session().generate("live")
        (req,) = fake.requests
        body = json.loads(req.data)
        self.assertEqual(req.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent")
        self.assertEqual(req.get_header("X-goog-api-key"), KEY)
        self.assertNotIn(KEY, req.full_url + req.data.decode())
        self.assertEqual(set(body), {"systemInstruction", "contents", "generationConfig", "store"})
        self.assertIs(body["store"], False)
        self.assertEqual(body["generationConfig"]["maxOutputTokens"], 32768)
        blob = req.data.decode()
        for secret in ("synthetic-token", "CALENDLY_TOKEN", "example.test"):
            self.assertNotIn(secret, blob)
        self.assertIn('trust=\\"untrusted\\"', blob)

    def test_adapter_is_vendor_independent(self):
        source = Path(gemini.__file__).read_text(encoding="utf-8").replace("Knows nothing about Calendly", "").lower()
        for word in ("calendly", "scheduled_events", "organization_uri", "connectorspec"):
            self.assertNotIn(word, source)
        self.assertNotIn("calendly", generate.SYSTEM_PROMPT.lower())
        req = gemini.build_request("Do it.", ["other vendor docs"], {"type": "object", "properties": {"x": {"type": "string", "maxLength": 3}}})
        self.assertEqual(req["generationConfig"]["responseFormat"]["text"]["schema"]["properties"]["x"], {"type": "string"})

    def test_provider_schema_keeps_the_whole_structure(self):
        self.assertEqual(gemini.provider_schema(SPEC_SCHEMA), SPEC_SCHEMA)  # already inside Gemini's documented subset

    def test_fingerprint_changes_with_every_input(self):
        pack = evidence_pack(SNAP)
        base = generate.fingerprint(PROFILE, BOTH, pack)
        others = [generate.fingerprint(PROFILE, ["users"], pack), generate.fingerprint(PROFILE, BOTH, pack[1:]),
                  generate.fingerprint({**PROFILE, "vendor": "other"}, BOTH, pack)]
        for module, target, value in ((generate, "PROMPT_VERSION", "other"), (gemini, "MODEL", "other"), (generate, "SYSTEM_PROMPT", "other"),
                                      (generate, "spec_schema", lambda _profile: {"type": "object"})):
            with mock.patch.object(module, target, value):
                others.append(generate.fingerprint(PROFILE, BOTH, pack))
        self.assertEqual(len({base, *others}), 8)


class LiveFlowTests(Base):
    def test_success_runs_the_exact_output_then_replays_without_a_key(self):
        raw = envelope(example_text())
        fake = self.provider(raw)
        s = self.session()
        s.generate("live")
        prov = s.generation["provenance"]
        folder = self.dir / prov["attempt_id"]
        self.assertEqual((folder / "raw_response.json").read_bytes(), raw)
        self.assertEqual((folder / "output.txt").read_text(encoding="utf-8"), example_text())
        self.assertEqual((prov["mode"], prov["model_requested"], prov["model_returned"], prov["usage"]["promptTokenCount"]),
                         ("live", gemini.MODEL, "gemini-3.1-flash-lite", 10))
        run = s.test("success")
        self.assertTrue(run["passed"])
        self.assertEqual((run["origin"]["attempt_id"], run["origin"]["output_sha256"]), (prov["attempt_id"], prov["output_sha256"]))
        for path in folder.iterdir():
            self.assertNotIn(KEY.encode(), path.read_bytes(), path.name)

        with env():  # restart without a key
            s2 = self.session()
            self.assertFalse(s2.view()["modes"]["providers"][0]["ready"])
            s2.generate("replay")
            p2 = s2.generation["provenance"]
            self.assertEqual((p2["mode"], p2["label"], p2["attempt_id"]), ("replay", "Saved Gemini replay", prov["attempt_id"]))
            self.assertEqual(s2.spec_hash, s.spec_hash)
            self.assertTrue(s2.test("success")["passed"])
            s2.set_inputs(["users"], [])
            self.assertIsNone(s2.view()["modes"]["providers"][0]["replay"])
            with self.assertRaises(GateError):
                s2.generate("replay")
            row = run_evals.run_case(json.loads((run_evals.HERE / "cases.json").read_text())["cases"][0], PROFILE, SNAP, False)
            self.assertEqual((row["status"], row["passed"]), ("graded_offline_from_saved_output", True))
        self.assertEqual(len(fake.requests), 1)

    def test_altered_output_is_not_replayed(self):
        self.provider(envelope(example_text()))
        s = self.session()
        s.generate("live")
        (self.dir / s.generation["provenance"]["attempt_id"] / "output.txt").write_text(example_text(["users"]), encoding="utf-8")
        with self.assertRaises(GateError):
            s.generate("replay")

    def test_provider_failures_are_actionable_single_shot_and_preserved(self):
        cases = [
            (http_error(429, "Quota exceeded", "RESOURCE_EXHAUSTED"), "quota_exhausted"),
            (http_error(402, "credits"), "billing_detected"),
            (http_error(400, "API key not valid.", "INVALID_ARGUMENT"), "invalid_key"),
            (http_error(401, "x", "UNAUTHENTICATED"), "invalid_key"),
            (http_error(403, "Project 1 must be verified before it can use the Free tier", "PERMISSION_DENIED"), "verification_required"),
            (http_error(403, "denied", "PERMISSION_DENIED"), "access_denied"),
            (http_error(404, "model not found", "NOT_FOUND"), "model_unavailable"),
            (http_error(400, "region", "FAILED_PRECONDITION"), "free_tier_unavailable"),
            (http_error(400, "schema too complex", "INVALID_ARGUMENT"), "request_rejected"),
            (http_error(503, "busy", "UNAVAILABLE"), "provider_unavailable"),
            (urllib.error.HTTPError("https://x.invalid", 302, "x", {"Location": "https://evil.invalid"}, io.BytesIO(b"")), "provider_unavailable"),
            (TimeoutError(), "timeout"), (urllib.error.URLError(TimeoutError()), "timeout"),
            (urllib.error.URLError(ConnectionRefusedError()), "network_error"),
            (b"<html>", "malformed_response"), (b"[]", "malformed_response"), (b"{}", "malformed_response"),
            (json.dumps({"promptFeedback": {"blockReason": "SAFETY"}}).encode(), "blocked"),
            (envelope("{}", "MAX_TOKENS"), "truncated"), (envelope("{}", "SAFETY"), "blocked"),
            (envelope("{oops"), "malformed_output"), (envelope("[1]"), "malformed_output"),
        ]
        seen = set()
        for result, code in cases:
            with self.subTest(code=code, result=str(result)[:60]):
                fake = self.provider(result)
                s = self.session()
                s.generate("example")
                before = s.spec_hash
                with self.assertRaises(GateError):
                    s.generate("live")
                err = s.view()["generation_error"]
                self.assertEqual(err["code"], code)
                self.assertTrue(err["action"])
                self.assertEqual(len(fake.requests), 1)  # never retried
                saved = json.loads((self.dir / err["attempt_id"] / "attempt.json").read_text(encoding="utf-8"))
                self.assertEqual((saved["status"], saved["error"]["code"]), ("failed", code))
                self.assertEqual((s.spec_hash, s.inflight), (before, None))
                self.assertIsNone(s.view()["modes"]["providers"][0]["replay"])
                seen.add(err["attempt_id"])
        self.assertEqual(len(seen), len(cases))

    def test_key_echoed_by_provider_is_scrubbed(self):
        self.provider(http_error(400, f"API key not valid: {KEY}", "INVALID_ARGUMENT"))
        s = self.session()
        with self.assertRaises(GateError) as ctx:
            s.generate("live")
        self.assertNotIn(KEY, str(ctx.exception) + json.dumps(s.view()))
        for path in self.dir.rglob("*.*"):
            if path.is_file():
                self.assertNotIn(KEY, path.read_text(encoding="utf-8"))

    def test_valid_json_that_breaks_the_spec_schema_is_blocked(self):
        self.provider(envelope('{"vendor": "calendly"}'))
        s = self.session()
        s.generate("live")
        self.assertEqual(s.validation["status"], "blocked")
        self.assertIsNone(s.code)
        json.dumps(s.view())
        with self.assertRaises(GateError):
            s.test("success")

    def test_duplicate_click_sends_one_request_and_stale_result_is_not_applied(self):
        started, release = threading.Event(), threading.Event()

        def slow(_n):
            started.set()
            release.wait(10)
            return envelope(example_text())

        fake = self.provider(slow)
        s = self.session()
        errors = []

        def first():
            try:
                s.generate("live")
            except GateError as exc:
                errors.append(str(exc))

        t = threading.Thread(target=first)
        t.start()
        self.assertTrue(started.wait(10))
        self.assertTrue(s.view()["inflight"])  # state stays readable during the call
        with self.assertRaisesRegex(GateError, "already running"):
            s.generate("live")
        s.set_inputs(["users"], [])
        release.set()
        t.join(10)
        self.assertEqual(len(fake.requests), 1)
        self.assertIn("changed while the model was running", errors[0])
        self.assertIsNone(s.generation)
        self.assertIsNone(s.inflight)
        s.set_inputs(BOTH, [])
        self.assertTrue(s.view()["modes"]["providers"][0]["replay"])  # the output that used quota is still usable


class EvalAndServerTests(Base):
    def test_cases_without_saved_output_are_pending(self):
        for case in json.loads((run_evals.HERE / "cases.json").read_text())["cases"]:
            vendor = case.get("vendor", "calendly")
            row = run_evals.run_case(case, load_vendor(vendor), load_snapshot(vendor), False)
            self.assertEqual((row["status"], row["passed"]), ("pending", None))

    def test_cross_site_posts_are_refused(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        base = f"http://127.0.0.1:{httpd.server_port}"

        def post(headers):
            req = urllib.request.Request(base + "/api/generate", data=b'{"mode":"nope"}', headers=headers, method="POST")
            try:
                return urllib.request.urlopen(req, timeout=5).status
            except urllib.error.HTTPError as exc:
                with exc:
                    return exc.code

        with mock.patch.object(server.Handler, "log_message", lambda *a: None):
            self.assertEqual(post({"Origin": "https://evil.example"}), 403)
            self.assertEqual(post({"Host": "evil.example"}), 403)
            self.assertEqual(post({"Origin": base}), 409)  # reaches the app, which rejects the mode


class OverloadTests(unittest.TestCase):
    def test_a_503_tells_the_operator_it_is_temporary_and_on_googles_side(self):
        err = gemini._http_error(503, json.dumps({"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}}).encode(), 1.0)
        self.assertEqual((err.code, err.http_status), ("provider_unavailable", 503))
        for phrase in ("overloaded", "temporary", "not caused by your key", "wait a few minutes", "Nothing was retried"):
            self.assertIn(phrase, err.action)


if __name__ == "__main__":
    unittest.main()
