"""Auth0 sign-in (OpenID Connect authorization code flow with PKCE), using only the standard library.

Two signed cookies, nothing stored on the server, so sign-in works on any instance (Vercel runs several):
  ib_user  who is signed in {sub, name, email, exp}, for 12 hours
  ib_flow  the state, nonce and PKCE verifier of one sign-in attempt, for 10 minutes

The ID token is read without checking its RSA signature, which would need a crypto library. This is allowed because the
token comes straight from Auth0's token endpoint over HTTPS, in exchange for the one-time code and the client secret
(OpenID Connect Core 1.0, section 3.1.3.7, item 6: "the TLS server validation MAY be used to validate the issuer in place
of checking the token signature"). The issuer, audience, expiry and nonce are still checked.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

USER_COOKIE = "ib_user"
FLOW_COOKIE = "ib_flow"
USER_TTL_S = 12 * 60 * 60
FLOW_TTL_S = 10 * 60
CLOCK_SKEW_S = 120
TOKEN_TIMEOUT_S = 10
_CONTROL = re.compile(r"[\x00-\x1f\x7f<>]")


class AuthError(Exception):
    """Sign-in failed. The message is safe to log; the visitor sees a short generic explanation."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def clean(value, limit: int = 80) -> str:
    """Names and emails from the identity provider, kept short and free of markup before they are shown or stored."""
    return _CONTROL.sub("", str(value or "")).strip()[:limit]


# ---- signed cookies
def _sign(secret: str, purpose: str, payload: str) -> str:
    key = hashlib.sha256(f"integration-builder-{purpose}-v1:".encode() + secret.encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def seal(secret: str, purpose: str, data: dict, ttl_s: int, now: float | None = None) -> str:
    body = json.dumps({**data, "exp": int((now or time.time()) + ttl_s)}, separators=(",", ":"))
    payload = _b64(body.encode())
    return f"{payload}.{_sign(secret, purpose, payload)}"


def unseal(secret: str, purpose: str, token: str, now: float | None = None) -> dict | None:
    """The cookie's contents if it is genuine, for this purpose, and unexpired; else None."""
    payload, _, signature = (token or "").partition(".")
    if not payload or not hmac.compare_digest(signature.encode(), _sign(secret, purpose, payload).encode()):
        return None
    try:
        data = json.loads(_unb64(payload))
        if int(data["exp"]) <= (now or time.time()):
            return None
        return data
    except (ValueError, KeyError, TypeError):
        return None


def user_cookie_value(secret: str, claims: dict) -> str:
    return seal(secret, "user", {"sub": clean(claims["sub"], 200), "name": clean(claims.get("name") or claims.get("nickname")),
                                 "email": clean(claims.get("email"), 200)}, USER_TTL_S)


def read_user(secret: str, token: str) -> dict | None:
    data = unseal(secret, "user", token)
    return {"sub": data["sub"], "name": data.get("name", ""), "email": data.get("email", "")} if data and data.get("sub") else None


# ---- the sign-in flow
def start(settings) -> tuple[str, str]:
    """A new attempt: (URL to send the browser to, value of the flow cookie)."""
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    query = urllib.parse.urlencode({
        "response_type": "code", "client_id": settings.auth0_client_id, "redirect_uri": redirect_uri(settings),
        "scope": "openid profile email", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256"})
    flow = seal(settings.auth_secret, "flow", {"state": state, "nonce": nonce, "verifier": verifier}, FLOW_TTL_S)
    return f"https://{settings.auth0_domain}/authorize?{query}", flow


def redirect_uri(settings) -> str:
    """Always built from the configured address, never from the request's Host header."""
    return f"{settings.base_url}/auth/callback"


def logout_url(settings) -> str:
    query = urllib.parse.urlencode({"client_id": settings.auth0_client_id, "returnTo": f"{settings.base_url}/"})
    return f"https://{settings.auth0_domain}/v2/logout?{query}"


def _post_token(settings, form: dict) -> dict:
    req = urllib.request.Request(f"https://{settings.auth0_domain}/oauth/token", method="POST",
                                 data=json.dumps(form).encode(), headers={"Content-Type": "application/json",
                                                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TOKEN_TIMEOUT_S) as resp:
            return json.loads(resp.read(200_000))
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                detail = json.loads(exc.read(10_000)).get("error", "")
            except ValueError:
                detail = ""
        raise AuthError(f"token endpoint answered HTTP {exc.code} {clean(detail, 60)}".strip()) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise AuthError(f"token endpoint unreachable: {type(exc).__name__}") from None


def finish(settings, flow_cookie: str, state: str, code: str, now: float | None = None, post=None) -> dict:
    """Check the returning browser against its own attempt, exchange the code and return the verified ID-token claims."""
    flow = unseal(settings.auth_secret, "flow", flow_cookie, now)
    if not flow:
        raise AuthError("no sign-in attempt in progress (the attempt cookie is missing, expired or altered)")
    if not state or not hmac.compare_digest(state.encode(), flow["state"].encode()):
        raise AuthError("state does not match the sign-in attempt")
    if not code:
        raise AuthError("no authorization code")
    tokens = (post or _post_token)(settings, {
        "grant_type": "authorization_code", "client_id": settings.auth0_client_id,
        "client_secret": settings.auth0_client_secret, "code": code, "code_verifier": flow["verifier"],
        "redirect_uri": redirect_uri(settings)})
    return check_id_token(settings, tokens.get("id_token", ""), flow["nonce"], now)


def check_id_token(settings, id_token: str, nonce: str, now: float | None = None) -> dict:
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        raise AuthError("the token response has no ID token")
    try:
        claims = json.loads(_unb64(parts[1]))
    except ValueError:
        raise AuthError("the ID token cannot be read") from None
    now = now or time.time()
    audience = claims.get("aud")
    if claims.get("iss") != f"https://{settings.auth0_domain}/":
        raise AuthError("the ID token was issued by someone else")
    if settings.auth0_client_id not in (audience if isinstance(audience, list) else [audience]):
        raise AuthError("the ID token is for a different application")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] + CLOCK_SKEW_S < now:
        raise AuthError("the ID token has expired")
    if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
        raise AuthError("the ID token's nonce does not match the sign-in attempt")
    if not claims.get("sub"):
        raise AuthError("the ID token names no user")
    return claims
