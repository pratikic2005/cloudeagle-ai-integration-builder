"""Gemini Developer API adapter: (instructions, text parts, JSON schema) -> raw JSON text.

Knows nothing about Calendly, connectors or CloudEagle. Standard library only, on purpose:
  * Google's SDK retries 429/5xx automatically; this adapter makes exactly ONE request per call.
  * The key is sent only in the x-goog-api-key header, only to the fixed host below, and redirects are refused.
There is no fallback model, no paid service tier and no tool use.
"""
from __future__ import annotations

import hmac
import http.client
import json
import os
import socket
import time
import urllib.error
import urllib.request

from .common import ProviderError, ProviderResult

ID = "gemini"
LABEL = "Gemini"
PROVIDER = "google-gemini-developer-api"
TIER_NOTE = "Free Tier confirmed by operator for this key (not verifiable by the app)"
DEFAULT_MODEL = "gemini-3.1-flash-lite"
MODEL = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL  # override in .env to try a stronger model
HOST = "https://generativelanguage.googleapis.com"
TIMEOUT_S = 180
MAX_RESPONSE_BYTES = 4_000_000
MAX_REQUEST_BYTES = 400_000          # bounded, text-only
GENERATION_LIMITS = {"maxOutputTokens": 32768, "thinkingConfig": {"thinkingLevel": "HIGH"}}
KEY_ENV = "GEMINI_API_KEY"
CONFIRM_ENV = "GEMINI_FREE_TIER_CONFIRMED"

# Subset documented at https://aistudio.google.com/docs/structured-output (checked 2026-12-16).
_SCHEMA_KEYS = {"type", "title", "description", "properties", "required", "additionalProperties", "enum", "format",
                "items", "prefixItems", "minItems", "maxItems", "minimum", "maximum", "anyOf"}


def status() -> dict:
    """Configuration gate. Says whether a live call is allowed; it cannot verify billing or remaining quota."""
    key = os.environ.get(KEY_ENV, "").strip()
    confirmed = os.environ.get(CONFIRM_ENV, "").strip()
    if not key:
        return {"ready": False, "code": "missing_key", "message": f"{KEY_ENV} is not set on the server.",
                "action": f"Set {KEY_ENV} in the server's environment and restart. Never paste it into this page or chat."}
    if not confirmed:
        return {"ready": False, "code": "tier_unconfirmed", "message": "The key's project tier is unknown.",
                "action": ("In AI Studio > Projects, check that this key's own project shows 'Set up billing' under Billing Tier "
                           f"(no billing account attached). Then set {CONFIRM_ENV} to the key's last 4 characters and restart.")}
    if not hmac.compare_digest(confirmed.encode(), key[-4:].encode()):
        return {"ready": False, "code": "tier_confirmation_mismatch",
                "message": "The Free Tier confirmation does not match the configured key.",
                "action": f"Re-check the project of the key now in use, then set {CONFIRM_ENV} to that key's last 4 characters."}
    return {"ready": True, "code": "ready",
            "message": "Key set; operator confirmed Free Tier for this key. The app cannot verify billing or remaining quota itself.",
            "action": ""}


def provider_schema(schema: dict) -> dict:
    """Reduce a JSON schema to Gemini's documented subset. The full schema is still checked locally afterwards."""
    out = {}
    for k, v in schema.items():
        if k not in _SCHEMA_KEYS:
            continue
        if k == "properties":
            out[k] = {name: provider_schema(sub) for name, sub in v.items()}
        elif k in ("items", "additionalProperties") and isinstance(v, dict):
            out[k] = provider_schema(v)
        elif k in ("anyOf", "prefixItems"):
            out[k] = [provider_schema(x) for x in v]
        else:
            out[k] = v
    return out


def build_request(instructions: str, parts: list[str], schema: dict) -> dict:
    return {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": p} for p in parts]}],
        "generationConfig": {**GENERATION_LIMITS, "responseFormat": {"text": {
            "mimeType": "APPLICATION_JSON", "schema": provider_schema(schema)}}},
        "store": False,
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):
        return None


def _urlopen(req, timeout):
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)


def _scrub(data: bytes, key: str) -> bytes:
    return data.replace(key.encode(), b"[REDACTED]") if key else data


def _http_error(code: int, raw: bytes, elapsed: float) -> ProviderError:
    try:
        err = json.loads(raw)["error"]
        message, reason = str(err.get("message", ""))[:600], str(err.get("status") or err.get("code") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        message, reason = "", ""
    low = (message + raw.decode("utf-8", "replace")).lower()
    detail = f"Gemini returned HTTP {code} {reason}".strip() + (f": {message}" if message else ".")

    def e(kind, action):
        return ProviderError(kind, detail, action, http_status=code, raw=raw, elapsed_s=elapsed)

    if code == 429:
        return e("quota_exhausted", "The project's free quota or rate limit was rejected. Nothing was retried. Check AI Studio > "
                                    "Rate limit for this project; daily quotas reset at midnight Pacific. Do not enable billing.")
    if code == 402:
        return e("billing_detected", "Stop: this response implies a prepaid/billed project. Use a key from a project with no billing account.")
    if "verif" in low and code == 403:
        return e("verification_required", "Complete the free device verification at AI Studio > Projects > Verify project. "
                                          "Do not choose 'Set up billing'.")
    if code == 401 or "api key not valid" in low or "api_key_invalid" in low or "expired" in low:
        return e("invalid_key", f"Create or re-check the key in AI Studio, update {KEY_ENV} and {CONFIRM_ENV}, and restart. "
                                "New keys can take about a minute to activate.")
    if code == 404:
        return e("model_unavailable", f"This key cannot use {MODEL}. Check model access in AI Studio. The app does not switch models.")
    if code == 403:
        return e("access_denied", "The key or project lacks access. Check its status in AI Studio > Projects. Do not enable billing.")
    if code == 400 and reason.upper() == "FAILED_PRECONDITION":
        return e("free_tier_unavailable", "The Free Tier is not available for this project or region. Do not enable billing; use replay or the example.")
    if code == 400:
        return e("request_rejected", "Gemini rejected the request (possibly schema complexity). The response is saved; this needs a code change, not a retry.")
    if code == 503:
        return e("provider_unavailable", "Google reports this model is overloaded right now (HTTP 503). That is temporary and is not caused "
                                         "by your key or this app. Nothing was retried automatically: wait a few minutes, then click again. "
                                         "The failed attempt is saved.")
    return e("provider_unavailable", "Temporary Gemini failure. Nothing was retried automatically; try again later.")


def _call(req, key: str, timeout: float, opener) -> tuple[bytes, float]:
    started = time.perf_counter()
    raw = b""
    try:
        with opener(req, timeout=timeout) as resp:
            raw = _scrub(resp.read(MAX_RESPONSE_BYTES + 1), key)
    except urllib.error.HTTPError as exc:
        try:
            body = _scrub(exc.read(MAX_RESPONSE_BYTES), key)
        except (OSError, http.client.HTTPException):
            body = b""
        raise _http_error(exc.code, body, round(time.perf_counter() - started, 2)) from None
    except (OSError, http.client.HTTPException) as exc:
        elapsed = round(time.perf_counter() - started, 2)
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)):
            raise ProviderError("timeout", f"No complete answer from Gemini within {timeout:g} s.",
                                "The attempt may still have used quota. Nothing was retried; try again when ready.", elapsed_s=elapsed) from None
        raise ProviderError("network_error", f"Could not reach Gemini ({type(reason).__name__}).",
                            "Check the server's internet connection, then try again.", elapsed_s=elapsed) from None
    elapsed = round(time.perf_counter() - started, 2)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("malformed_response", "Gemini's response exceeded the size limit.", "Generate again.", raw=raw, elapsed_s=elapsed)
    return raw, elapsed


def generate(instructions: str, parts: list[str], schema: dict, *, opener=_urlopen, timeout: float = TIMEOUT_S) -> ProviderResult:
    """Exactly one billable-shaped request. Refuses to run unless status() is ready."""
    gate = status()
    if not gate["ready"]:
        raise ProviderError(gate["code"], gate["message"], gate["action"])
    key = os.environ[KEY_ENV].strip()
    data = json.dumps(build_request(instructions, parts, schema)).encode()
    if len(data) > MAX_REQUEST_BYTES:
        raise ProviderError("request_too_large", f"Request is {len(data)} bytes (limit {MAX_REQUEST_BYTES}).", "Reduce the documentation set.")
    req = urllib.request.Request(f"{HOST}/v1beta/models/{MODEL}:generateContent", data=data, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    raw, elapsed = _call(req, key, timeout, opener)

    def bad(code, message, action="The raw output is saved with this attempt. Generate again for a separate attempt.", meta=None):
        return ProviderError(code, message, action, http_status=200, raw=raw, elapsed_s=elapsed, meta=meta)

    try:
        body = json.loads(raw)
    except ValueError:
        raise bad("malformed_response", "Gemini's HTTP response was not valid JSON.") from None
    if not isinstance(body, dict):
        raise bad("malformed_response", "Gemini's HTTP response had an unexpected shape.")
    usage = body.get("usageMetadata")
    meta = {"model_returned": body.get("modelVersion"), "response_id": body.get("responseId"),
            "usage": usage if isinstance(usage, dict) else None, "finish_reason": None}
    feedback = body.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        raise bad("blocked", f"Gemini blocked the request ({feedback['blockReason']}).", meta=meta)
    try:
        cand = body["candidates"][0]
        meta["finish_reason"] = cand.get("finishReason")
        out = "".join(p["text"] for p in (cand.get("content") or {}).get("parts", []) if "text" in p and not p.get("thought"))
    except (KeyError, IndexError, TypeError, AttributeError):
        raise bad("malformed_response", "Gemini returned no usable candidate.", meta=meta) from None
    if meta["finish_reason"] == "MAX_TOKENS":
        raise bad("truncated", "Gemini's output hit the token limit and is incomplete.", meta=meta)
    if meta["finish_reason"] != "STOP" or not out:
        raise bad("blocked", f"Gemini stopped without a complete answer ({meta['finish_reason']}).", meta=meta)
    return ProviderResult(out, raw, elapsed, meta)


def check_model(*, opener=_urlopen) -> dict:
    """Metadata lookup (models.get): confirms the key can see the model. Generates nothing; does not reveal tier or quota."""
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        gate = status()
        raise ProviderError(gate["code"], gate["message"], gate["action"])
    raw, _ = _call(urllib.request.Request(f"{HOST}/v1beta/models/{MODEL}", headers={"x-goog-api-key": key}), key, 20, opener)
    try:
        m = json.loads(raw)
        return {k: m.get(k) for k in ("name", "displayName", "version", "supportedGenerationMethods", "inputTokenLimit", "outputTokenLimit")}
    except (ValueError, AttributeError):
        raise ProviderError("malformed_response", "Model lookup returned an unexpected shape.", "Try again.", raw=raw) from None


if __name__ == "__main__":  # python -m builder.providers.gemini
    print("gate:", json.dumps(status(), indent=1))
    try:
        print("model:", json.dumps(check_model(), indent=1))
    except ProviderError as err:
        print("model check:", json.dumps(err.to_dict(), indent=1))
