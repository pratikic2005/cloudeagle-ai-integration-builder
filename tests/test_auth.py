"""Auth0 sign-in: the OpenID Connect checks, the signed cookies and the access rules. No real Auth0 call is made:
the token endpoint is replaced by a stand-in that returns ID tokens built here."""
from __future__ import annotations

import base64
import dataclasses
import json
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from app import auth, server
from app.config import Settings
from app.state import Session

CALENDLY = "https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer"
SETTINGS = Settings(auth0_domain="tenant.example.auth0.com", auth0_client_id="client-123", auth0_client_secret="s3cret",
                    auth_secret="x" * 40, base_url="https://builder.example.com", live_per_user_hour=2)


def _b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def id_token(nonce: str, **overrides) -> str:
    claims = {"iss": "https://tenant.example.auth0.com/", "aud": "client-123", "exp": time.time() + 600,
              "sub": "google-oauth2|42", "name": "Ada Lovelace", "email": "ada@example.test", "nonce": nonce, **overrides}
    return f"{_b64({'alg': 'RS256'})}.{_b64(claims)}.signature-not-checked"


class OidcChecks(unittest.TestCase):
    def _attempt(self):
        location, flow = auth.start(SETTINGS)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
        data = auth.unseal(SETTINGS.auth_secret, "flow", flow)
        return location, q, flow, data

    def test_authorize_url_uses_pkce_and_the_configured_callback(self):
        location, q, _, data = self._attempt()
        self.assertTrue(location.startswith("https://tenant.example.auth0.com/authorize?"))
        self.assertEqual(q["redirect_uri"], ["https://builder.example.com/auth/callback"])
        self.assertEqual(q["code_challenge_method"], ["S256"])
        self.assertEqual(q["scope"], ["openid profile email"])
        self.assertEqual(q["state"], [data["state"]])
        self.assertNotIn(data["verifier"], location)  # only the challenge travels through the browser

    def test_a_good_round_trip_returns_the_claims_and_sends_the_verifier(self):
        _, _, flow, data = self._attempt()
        sent = {}

        def post(settings, form):
            sent.update(form)
            return {"id_token": id_token(data["nonce"])}
        claims = auth.finish(SETTINGS, flow, data["state"], "the-code", post=post)
        self.assertEqual(claims["sub"], "google-oauth2|42")
        self.assertEqual((sent["code_verifier"], sent["code"], sent["client_secret"]), (data["verifier"], "the-code", "s3cret"))

    def test_every_bad_answer_is_refused(self):
        _, _, flow, data = self._attempt()
        n = data["nonce"]
        cases = {
            "wrong state": (flow, "not-the-state", lambda s, f: {"id_token": id_token(n)}),
            "no attempt cookie": ("", data["state"], lambda s, f: {"id_token": id_token(n)}),
            "tampered attempt cookie": (flow[:-2] + "00", data["state"], lambda s, f: {"id_token": id_token(n)}),
            "wrong issuer": (flow, data["state"], lambda s, f: {"id_token": id_token(n, iss="https://evil.example/")}),
            "wrong audience": (flow, data["state"], lambda s, f: {"id_token": id_token(n, aud="someone-else")}),
            "expired": (flow, data["state"], lambda s, f: {"id_token": id_token(n, exp=time.time() - 3600)}),
            "nonce mismatch": (flow, data["state"], lambda s, f: {"id_token": id_token("other")}),
            "no subject": (flow, data["state"], lambda s, f: {"id_token": id_token(n, sub="")}),
            "no id token": (flow, data["state"], lambda s, f: {"access_token": "x"}),
        }
        for name, (cookie, state, post) in cases.items():
            with self.subTest(name):
                with self.assertRaises(auth.AuthError):
                    auth.finish(SETTINGS, cookie, state, "code", post=post)

    def test_audience_may_be_a_list(self):
        self.assertTrue(auth.check_id_token(SETTINGS, id_token("n", aud=["client-123", "api"]), "n"))

    def test_attempt_cookie_expires(self):
        _, _, flow, data = self._attempt()
        with self.assertRaises(auth.AuthError):
            auth.finish(SETTINGS, flow, data["state"], "code", now=time.time() + auth.FLOW_TTL_S + 5,
                        post=lambda s, f: {"id_token": id_token(data["nonce"])})

    def test_user_cookie_is_signed_and_purpose_bound(self):
        value = auth.user_cookie_value(SETTINGS.auth_secret, {"sub": "a|1", "name": "<b>Ada</b>", "email": "ada@example.test"})
        user = auth.read_user(SETTINGS.auth_secret, value)
        self.assertEqual(user, {"sub": "a|1", "name": "bAda/b", "email": "ada@example.test"})  # markup characters removed
        self.assertIsNone(auth.read_user("y" * 40, value))  # another secret
        self.assertIsNone(auth.read_user(SETTINGS.auth_secret, value[:-1] + ("0" if value[-1] != "0" else "1")))
        _, flow = auth.start(SETTINGS)
        self.assertIsNone(auth.read_user(SETTINGS.auth_secret, flow))  # an attempt cookie is not a sign-in


class SettingsChecks(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(Settings().auth_mode, "none")
        self.assertEqual(Settings(password="pw").auth_mode, "password")
        self.assertEqual(SETTINGS.auth_mode, "auth0")
        self.assertEqual(dataclasses.replace(SETTINGS, auth0_client_secret="").auth_mode, "broken")
        self.assertEqual(dataclasses.replace(SETTINGS, auth_secret="short").auth_mode, "broken")
        self.assertEqual(dataclasses.replace(SETTINGS, base_url="https://x.example/path").auth_mode, "broken")
        self.assertEqual(dataclasses.replace(SETTINGS, auth0_domain="https://bad domain").auth_mode, "broken")


class SignInHttp(unittest.TestCase):
    def start_server(self, settings):
        self.addCleanup(server.configure, Settings())
        server.configure(settings)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.base = f"http://127.0.0.1:{httpd.server_port}"
        patcher = mock.patch.object(server.Handler, "log_message", lambda *a: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.jar = {}

    def call(self, path, body=None, cookies=None):
        jar = self.jar if cookies is None else cookies
        headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in jar.items())} if jar else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     method="GET" if body is None else "POST", headers=headers)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            resp = opener.open(req, timeout=20)
        except urllib.error.HTTPError as exc:
            resp = exc
        with resp:
            raw = resp.read()
            for cookie in resp.headers.get_all("Set-Cookie") or []:
                name, _, rest = cookie.partition("=")
                value = rest.split(";")[0]
                if "Max-Age=0" in cookie:
                    jar.pop(name, None)
                else:
                    jar[name] = value
            return resp.status, resp.headers, raw

    def sign_in(self, nonce_override=None):
        status, headers, _ = self.call("/auth/start")
        self.assertEqual(status, 302)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)
        token = id_token(nonce_override or q["nonce"][0])
        with mock.patch.object(auth, "_post_token", lambda settings, form: {"id_token": token}):
            return self.call(f"/auth/callback?code=c&state={q['state'][0]}")

    def test_signed_out_visitors_are_sent_to_the_sign_in_page(self):
        self.start_server(SETTINGS)
        status, headers, _ = self.call("/")
        self.assertEqual((status, headers["Location"]), (302, "/login"))
        status, _, body = self.call("/api/state")
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(body)["signin"], "/login")
        status, _, body = self.call("/login")
        self.assertEqual(status, 200)
        self.assertIn(b"/auth/start", body)
        self.assertEqual(self.call("/static/css/login.css")[0], 200)
        self.assertEqual(self.call("/healthz")[0], 200)

    def test_full_sign_in_then_approval_records_the_person(self):
        self.start_server(SETTINGS)
        status, headers, _ = self.sign_in()
        self.assertEqual((status, headers["Location"]), (302, "/"))
        self.assertIn(auth.USER_COOKIE, self.jar)
        self.assertNotIn(auth.FLOW_COOKIE, self.jar)  # one attempt, one use
        self.assertEqual(self.call("/login")[1]["Location"], "/")  # already signed in
        self.call("/api/source", {"url": CALENDLY, "mode": "captured"})
        self.call("/api/generate", {"mode": "example"})
        self.call("/api/test", {"scenario": "success"})
        status, _, body = self.call("/api/approve", {})
        state = json.loads(body)["state"]
        self.assertEqual(status, 200)
        self.assertEqual(state["approval"]["approved_by"], {"name": "Ada Lovelace", "email": "ada@example.test"})
        self.assertEqual(state["server"]["user"]["name"], "Ada Lovelace")
        self.assertTrue(any("Approved by Ada Lovelace" in e["text"] for e in state["events"]))
        self.assertEqual(state["versions"][0]["approval"]["approved_by"]["name"], "Ada Lovelace")

    def test_a_bad_callback_goes_back_to_the_sign_in_page(self):
        self.start_server(SETTINGS)
        status, headers, _ = self.sign_in(nonce_override="wrong")
        self.assertEqual((status, headers["Location"]), (302, "/login?error=failed"))
        self.assertNotIn(auth.USER_COOKIE, self.jar)
        status, headers, _ = self.call("/auth/callback?error=access_denied&state=x")
        self.assertEqual(headers["Location"], "/login?error=cancelled")
        status, headers, _ = self.call("/auth/callback?code=c&state=x", cookies={})
        self.assertEqual(headers["Location"], "/login?error=expired")

    def test_sign_out_clears_the_cookies_and_goes_to_auth0(self):
        self.start_server(SETTINGS)
        self.sign_in()
        status, headers, _ = self.call("/logout")
        self.assertEqual(status, 302)
        self.assertTrue(headers["Location"].startswith("https://tenant.example.auth0.com/v2/logout?"))
        self.assertIn(urllib.parse.quote("https://builder.example.com/", safe=""), headers["Location"])
        self.assertNotIn(auth.USER_COOKIE, self.jar)
        self.assertEqual(self.call("/api/state")[0], 401)

    def test_half_configured_sign_in_refuses_everything(self):
        self.start_server(dataclasses.replace(SETTINGS, auth0_client_secret=""))
        status, _, body = self.call("/")
        self.assertEqual(status, 503)
        self.assertIn(b"AUTH0_CLIENT_SECRET", body)
        self.assertEqual(self.call("/healthz")[0], 200)

    def test_without_auth0_the_sign_in_paths_just_go_home(self):
        self.start_server(Settings())
        self.assertEqual(self.call("/login")[1]["Location"], "/")
        self.assertEqual(self.call("/api/state")[0], 200)

    def test_cookies_are_secure_on_an_https_deployment(self):
        self.start_server(SETTINGS)
        _, headers, _ = self.call("/auth/start")
        self.assertIn("Secure", headers["Set-Cookie"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])


class PerPersonQuota(unittest.TestCase):
    def test_a_person_cannot_exceed_their_own_cap(self):
        from app.limits import LiveQuota
        from app.state import GateError
        session = Session()
        session.set_source(CALENDLY, "captured")
        quota = LiveQuota(1)
        provider = mock.Mock(**{"status.return_value": {"ready": True}})
        session._reserve_live_call(provider, quota)  # first one is allowed
        with self.assertRaises(GateError) as caught:
            session._reserve_live_call(provider, quota)
        self.assertIn("1 live generation(s) per hour", str(caught.exception))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


if __name__ == "__main__":
    unittest.main()


class BusyAttemptsAreFree(unittest.TestCase):
    """A provider that is overloaded or refuses the call produces nothing, so it must not use up the hourly allowance."""

    def _session_with_failing_provider(self, code):
        from builder import generate, providers
        from builder.providers.common import ProviderError
        session = Session()
        session.set_source(CALENDLY, "captured")
        provider = mock.Mock(LABEL="Gemini", MODEL="m", **{"status.return_value": {"ready": True}})
        failure = generate.GenerationError(ProviderError(code, "busy", "wait"), "attempt-1", None)
        patches = [mock.patch.object(providers, "get", return_value=provider),
                   mock.patch.object(generate, "generate_live", side_effect=failure)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return session

    def test_overloaded_and_refused_attempts_are_given_back(self):
        from app.limits import LiveQuota
        from app.state import GateError
        for code in ("provider_unavailable", "quota_exhausted", "network_error"):
            with self.subTest(code=code):
                session = self._session_with_failing_provider(code)
                person, server_wide = LiveQuota(3), LiveQuota(10)
                session.quota = server_wide
                with self.assertRaises(GateError):
                    session.generate("live", user_quota=person)
                self.assertEqual((person.snapshot()["used"], server_wide.snapshot()["used"]), (0, 0))

    def test_a_timeout_still_counts(self):
        from app.limits import LiveQuota
        from app.state import GateError
        session = self._session_with_failing_provider("timeout")
        person = LiveQuota(3)
        with self.assertRaises(GateError):
            session.generate("live", user_quota=person)
        self.assertEqual(person.snapshot()["used"], 1)

    def test_server_cap_refusal_does_not_count_against_the_person(self):
        from app.limits import LiveQuota
        from app.state import GateError
        session = self._session_with_failing_provider("timeout")
        person, server_wide = LiveQuota(3), LiveQuota(1)
        server_wide.take()  # the server-wide hour is already used up
        session.quota = server_wide
        with self.assertRaises(GateError):
            session.generate("live", user_quota=person)
        self.assertEqual(person.snapshot()["used"], 0)
