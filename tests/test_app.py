"""Deployment-facing behaviour: .env loading, setup writer, live quota, per-visitor sessions and the HTTP layer
(static files, security headers, password gate, hosted-mode origin rules). Offline; no model is contacted."""
from __future__ import annotations

import base64
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from app import server, setup
from app.config import Settings
from app.limits import LiveQuota
from app.sessions import SessionStore
from app.state import GateError, Session
from builder import envfile, generate, harness
from builder.providers.gemini import ProviderError

CALENDLY = "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer"


class EnvFileTests(unittest.TestCase):
    def test_parse_handles_comments_quotes_and_export(self):
        text = "# note\nA=1\nexport B = two words \nC=\"quoted # not a comment\"\nD=plain # trailing\nE=   # only a comment\n\nbroken line\n"
        self.assertEqual(envfile.parse(text), {"A": "1", "B": "two words", "C": "quoted # not a comment", "D": "plain", "E": ""})

    def test_existing_environment_is_never_overridden(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            path.write_text("KEEP=from-file\nNEW=from-file\n", encoding="utf-8")
            with mock.patch.dict("os.environ", {"KEEP": "from-host"}, clear=False):
                applied = envfile.load_dotenv(path)
                import os
                self.assertEqual((os.environ["KEEP"], os.environ["NEW"]), ("from-host", "from-file"))
                os.environ.pop("NEW")
        self.assertEqual(applied, ["NEW"])

    def test_missing_file_is_fine(self):
        self.assertEqual(envfile.load_dotenv(Path("does-not-exist.env")), [])

    def test_setup_writer_keeps_other_lines(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / ".env"
            path.write_text("# mine\nAPP_PASSWORD=x\nGEMINI_API_KEY=old\n", encoding="utf-8")
            setup.write_env(path, {"GEMINI_API_KEY": "new", "GEMINI_FREE_TIER_CONFIRMED": "wxyz"})
            self.assertEqual(path.read_text(encoding="utf-8").splitlines(),
                             ["# mine", "APP_PASSWORD=x", "GEMINI_API_KEY=new", "GEMINI_FREE_TIER_CONFIRMED=wxyz"])


class SetupCommandTests(unittest.TestCase):
    KEY = "AIza" + "x" * 31 + "WXYZ"

    def run_setup(self, key, answer, check=None, saved="", answers=None):
        """Run setup.main() with a temp .env, scripted prompts and a stubbed model check. Returns (exit code, env text or None)."""
        replies = iter(answers or [answer])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(setup, "DEFAULT_PATH", Path(d) / ".env"), \
                mock.patch.object(setup.getpass, "getpass", return_value=key), mock.patch("builtins.input", side_effect=lambda *_: next(replies)), \
                mock.patch.object(setup.gemini, "check_model", **(check or {"return_value": {"displayName": "Test model", "inputTokenLimit": 1}})), \
                mock.patch.dict("os.environ", {setup.gemini.KEY_ENV: saved}), mock.patch("builtins.print"):
            code = setup.main()
            path = Path(d) / ".env"
            return code, path.read_text(encoding="utf-8") if path.exists() else None

    def test_an_already_saved_key_can_be_reused_without_retyping(self):
        code, text = self.run_setup("never-asked", None, saved=self.KEY, answers=["", "y"])  # Enter = reuse, then confirm Free Tier
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines(), [f"GEMINI_API_KEY={self.KEY}", "GEMINI_FREE_TIER_CONFIRMED=WXYZ"])

    def test_declining_the_saved_key_asks_for_a_new_one(self):
        other = "AIza" + "y" * 31 + "ABCD"
        code, text = self.run_setup(other, None, saved=self.KEY, answers=["n", "y"])
        self.assertEqual((code, text.splitlines()[0]), (0, f"GEMINI_API_KEY={other}"))

    def test_saves_key_and_free_tier_confirmation(self):
        code, text = self.run_setup(self.KEY, "y")
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines(), [f"GEMINI_API_KEY={self.KEY}", "GEMINI_FREE_TIER_CONFIRMED=WXYZ"])

    def test_nothing_is_saved_without_the_free_tier_confirmation_or_with_a_junk_key(self):
        self.assertEqual(self.run_setup(self.KEY, "n"), (1, None))
        self.assertEqual(self.run_setup("short", "y"), (1, None))
        self.assertEqual(self.run_setup("has a space " + "x" * 30, "y"), (1, None))

    def test_a_rejected_key_is_saved_but_reported(self):
        failure = ProviderError("invalid_key", "bad key", "Check the key")
        code, text = self.run_setup(self.KEY, "y", check={"side_effect": failure})
        self.assertEqual(code, 2)
        self.assertIn("GEMINI_API_KEY=", text)


class OpenRouterSetupTests(unittest.TestCase):
    KEY = "sk-or-v1-" + "x" * 30

    def run_setup(self, key="", saved="", answers=(), check=None, existing=""):
        """setup.main(["openrouter"]) with a temp .env, scripted prompts and a stubbed check. Returns (exit code, env text)."""
        replies = iter(answers)
        ok = {"model": "m", "listed": True, "free": True, "structured_outputs": True, "context_length": 1, "key_is_free_tier": True, "usage": 0}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(setup, "DEFAULT_PATH", Path(d) / ".env"), \
                mock.patch.object(setup.getpass, "getpass", return_value=key), \
                mock.patch("builtins.input", side_effect=lambda *_: next(replies)), \
                mock.patch.object(setup.openrouter, "check_model", **(check or {"return_value": ok})), \
                mock.patch.dict("os.environ", {setup.openrouter.KEY_ENV: saved}), mock.patch("builtins.print"):
            path = Path(d) / ".env"
            if existing:
                path.write_text(existing, encoding="utf-8")
            code = setup.main(["openrouter"])
            return code, path.read_text(encoding="utf-8") if path.exists() else None

    def test_saves_the_key_without_any_tier_question_and_keeps_other_settings(self):
        code, text = self.run_setup(self.KEY, existing="GEMINI_API_KEY=g\nGEMINI_FREE_TIER_CONFIRMED=abcd\n")
        self.assertEqual(code, 0)  # no input() call was scripted, so asking a question would have failed the test
        self.assertEqual(text.splitlines(), ["GEMINI_API_KEY=g", "GEMINI_FREE_TIER_CONFIRMED=abcd", f"OPENROUTER_API_KEY={self.KEY}"])

    def test_junk_keys_are_rejected_and_a_saved_key_can_be_reused(self):
        self.assertEqual(self.run_setup("short"), (1, None))
        code, text = self.run_setup(saved=self.KEY, answers=[""])
        self.assertEqual((code, text.strip()), (0, f"OPENROUTER_API_KEY={self.KEY}"))

    def test_the_check_decides_the_exit_code(self):
        weak = {"model": "m", "listed": True, "free": True, "structured_outputs": False, "context_length": 1, "key_is_free_tier": True, "usage": 0}
        self.assertEqual(self.run_setup(self.KEY, check={"return_value": weak})[0], 2)  # saved, but this model cannot return strict JSON
        failure = setup.openrouter.ProviderError("invalid_key", "bad", "fix it")
        code, text = self.run_setup(self.KEY, check={"side_effect": failure})
        self.assertEqual(code, 2)
        self.assertIn("OPENROUTER_API_KEY=", text)

    def test_unknown_provider_prints_usage(self):
        with mock.patch("builtins.print") as shown:
            self.assertEqual(setup.main(["nope"]), 1)
        self.assertIn("openrouter", shown.call_args[0][0])


class RunFolderTests(unittest.TestCase):
    def test_only_the_newest_run_folders_are_kept(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(harness, "RUNS", Path(d)):
            for name in ("20260101T000000Z-a", "20260102T000000Z-b", "20260103T000000Z-c", "20260104T000000Z-d"):
                (Path(d) / name).mkdir()
            (Path(d) / "notes.txt").write_text("not a run", encoding="utf-8")
            harness.prune_runs(keep=2)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["20260103T000000Z-c", "20260104T000000Z-d", "notes.txt"])


class QuotaAndSessionTests(unittest.TestCase):
    def test_quota_is_a_sliding_hour(self):
        now = [0.0]
        quota = LiveQuota(2, clock=lambda: now[0])
        self.assertEqual([quota.take(), quota.take(), quota.take()], [True, True, False])
        self.assertEqual(quota.snapshot()["remaining"], 0)
        now[0] = 3601
        self.assertTrue(quota.take())

    def test_zero_means_unlimited(self):
        quota = LiveQuota(0)
        self.assertTrue(all(quota.take() for _ in range(50)))
        self.assertIsNone(quota.snapshot()["remaining"])

    def test_live_generation_counts_against_the_shared_quota(self):
        quota = LiveQuota(1)
        failure = generate.GenerationError(ProviderError("timeout", "slow", "try later"), None, None)
        sessions = [Session(quota=quota), Session(quota=quota)]
        for s in sessions:
            s.set_source(CALENDLY, "captured")
        with mock.patch.object(generate.gemini, "status", return_value={"ready": True}), \
                mock.patch.object(generate, "generate_live", side_effect=failure):
            with self.assertRaisesRegex(GateError, "Generation failed"):
                sessions[0].generate("live")
            with self.assertRaisesRegex(GateError, "1 live generations per hour"):
                sessions[1].generate("live")  # a different visitor, same server-wide cap

    def test_unconfigured_gemini_does_not_spend_quota(self):
        quota = LiveQuota(1)
        s = Session(quota=quota)
        s.set_source(CALENDLY, "captured")
        with mock.patch.object(generate.gemini, "status", return_value={"ready": False, "code": "missing_key", "message": "m", "action": "a"}):
            with self.assertRaises(GateError):
                s.generate("live")
        self.assertEqual(quota.snapshot()["used"], 0)

    def test_sessions_are_separate_expire_and_are_capped(self):
        now = [0.0]
        store = SessionStore(ttl_s=100, max_sessions=2, clock=lambda: now[0])
        sid_a, a, created = store.get(None)
        self.assertTrue(created)
        self.assertEqual(store.get(sid_a)[1], a)
        sid_b, b, _ = store.get(None)
        self.assertIsNot(a, b)
        now[0] = 10
        store.get(sid_a)                       # a is now more recent than b
        sid_c, _, _ = store.get(None)          # cap of 2: b (least recent) is evicted
        self.assertEqual((store.get(sid_a)[2], store.get(sid_b)[2]), (False, True))
        now[0] = 500
        self.assertTrue(store.get(sid_c)[2])   # idle past the TTL: a fresh session replaces it


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(server.configure, Settings())
        server.configure(Settings())
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        patcher = mock.patch.object(server.Handler, "log_message", lambda *a: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, path, *, method="GET", headers=None, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.headers, exc.read()

    def cookie_of(self, headers) -> dict:
        return {"Cookie": headers["Set-Cookie"].split(";")[0]}

    def test_health_index_and_assets(self):
        self.assertEqual(self.call("/healthz")[0], 200)
        status, headers, body = self.call("/")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/html; charset=utf-8"))
        self.assertIn(b"main.js", body)
        for path, ctype in (("/static/css/styles.css", "text/css"), ("/static/js/main.js", "text/javascript"),
                            ("/static/js/views/shell.js", "text/javascript"), ("/static/fonts/geist-latin.woff2", "font/woff2")):
            status, headers, _ = self.call(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(ctype), path)

    def test_a_state_that_cannot_be_shown_is_reset_not_a_dropped_connection(self):
        """Regression: a vendor without a test fixture made the view raise after the action, and the browser saw
        "Could not reach the server". Now the visitor's session starts over and the reply is still JSON."""
        status, headers, _ = self.call("/api/state")
        cookie = self.cookie_of(headers)
        from app.state import Session
        calls = {"n": 0}
        original = Session.view

        def flaky(session):
            calls["n"] += 1
            if calls["n"] == 1:
                raise FileNotFoundError("fixtures/acme/synthetic_org.json")
            return original(session)

        with mock.patch.object(Session, "view", flaky), mock.patch("traceback.print_exc"):
            status, _, body = self.call("/api/state", headers=cookie)
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertIn("reset", state["events"][-1]["text"])

    def test_slack_docs_url_loads_over_http(self):
        status, headers, _ = self.call("/api/state")
        origin = {**self.cookie_of(headers), "Origin": self.base, "Content-Type": "application/json"}
        status, _, body = self.call("/api/source", method="POST", headers=origin,
                                    body={"url": "https://docs.slack.dev/apis/web-api/pagination/", "mode": "captured"})
        self.assertEqual(status, 200, body)
        state = json.loads(body)["state"]
        self.assertEqual(state["vendor"]["vendor"], "slack")
        self.assertEqual(state["datasets"], ["users", "channels"])
        status, _, body = self.call("/api/vendors")
        self.assertLessEqual({"calendly", "slack"}, {v["vendor"] for v in json.loads(body)["vendors"] if v["ready"]})

    def test_static_route_cannot_escape_its_folder_or_serve_other_types(self):
        for path in ("/static/../server.py", "/static/..%2fserver.py", "/static/%2e%2e/state.py", "/static/js/missing.js",
                     "/static/js", "/static/../../README.md"):
            self.assertEqual(self.call(path)[0], 404, path)
        # A real file with an allowed extension just outside the static folder: only the containment check stops this one.
        probe = server.STATIC.parent / "_probe.css"
        probe.write_text("secret", encoding="utf-8")
        self.addCleanup(probe.unlink)
        self.assertEqual(self.call("/static/../_probe.css")[0], 404)
        self.assertEqual(self.call("/static/css/../../_probe.css")[0], 404)

    def test_security_headers_and_cookie_flags(self):
        _, headers, _ = self.call("/api/state")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        cookie = headers["Set-Cookie"]
        self.assertTrue(cookie.startswith("ib_sid=") and "HttpOnly" in cookie and "SameSite=Lax" in cookie)
        self.assertNotIn("Secure", cookie)
        _, proxied, _ = self.call("/api/state", headers={"X-Forwarded-Proto": "https"})
        self.assertIn("Secure", proxied["Set-Cookie"])

    def test_visitors_do_not_share_state(self):
        _, first, _ = self.call("/api/state")
        alice = self.cookie_of(first)
        self.assertEqual(self.call("/api/source", method="POST", headers=alice, body={"url": CALENDLY, "mode": "captured"})[0], 200)
        state = lambda headers: json.loads(self.call("/api/state", headers=headers)[2])
        self.assertIsNotNone(state(alice)["source"])
        _, second, _ = self.call("/api/state")
        self.assertIsNone(state(self.cookie_of(second))["source"])
        self.assertIsNotNone(state(alice)["source"])

    def test_state_reports_server_facts_for_the_ui(self):
        info = json.loads(self.call("/api/state")[2])["server"]
        self.assertEqual((info["hosted"], info["password_protected"]), (False, False))
        self.assertEqual(info["live_quota"]["limit"], 10)

    def test_password_protects_everything_except_health(self):
        server.configure(Settings(host="0.0.0.0", password="s3cret"))
        self.assertEqual(self.call("/healthz")[0], 200)
        status, headers, _ = self.call("/")
        self.assertEqual(status, 401)
        self.assertIn("Basic", headers["WWW-Authenticate"])
        basic = lambda pw: {"Authorization": "Basic " + base64.b64encode(f"anyone:{pw}".encode()).decode()}
        self.assertEqual(self.call("/", headers=basic("wrong"))[0], 401)
        self.assertEqual(self.call("/", headers=basic("s3cret"))[0], 200)
        self.assertEqual(self.call("/api/state", headers={"Authorization": "Basic !!notbase64"})[0], 401)

    def test_hosted_mode_accepts_its_own_host_but_still_refuses_cross_site_posts(self):
        server.configure(Settings(host="0.0.0.0"))
        own = {"Host": "builder.example.com", "Origin": "https://builder.example.com"}
        self.assertEqual(self.call("/api/state", headers={"Host": "builder.example.com"})[0], 200)
        self.assertEqual(self.call("/api/generate", method="POST", headers=own, body={"mode": "nope"})[0], 409)
        evil = {"Host": "builder.example.com", "Origin": "https://evil.example"}
        self.assertEqual(self.call("/api/generate", method="POST", headers=evil, body={"mode": "nope"})[0], 403)

    def test_local_mode_rejects_foreign_host_headers_on_reads_too(self):
        self.assertEqual(self.call("/api/state", headers={"Host": "evil.example"})[0], 403)

    def test_a_second_server_cannot_share_a_port_with_a_running_one(self):
        with self.assertRaises(OSError):  # a stale copy must never keep answering while a new one claims to run
            server.Server(("127.0.0.1", self.httpd.server_port), server.Handler).server_close()

    def test_malformed_posts_are_rejected_cleanly(self):
        for body, expected in ((b"not json", 400), (b"[1,2]", 400), (b"x" * 70_000, 413)):
            req = urllib.request.Request(self.base + "/api/reset", data=body, method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(ctx.exception.code, expected)
            ctx.exception.close()


if __name__ == "__main__":
    unittest.main()
