"""OpenRouter adapter (OpenAI-compatible chat completions): (instructions, text parts, JSON schema) -> raw JSON text.

Used for NVIDIA Nemotron on OpenRouter's free models. Knows nothing about connectors or CloudEagle. Standard library only,
on purpose:
  * exactly ONE request per call, no retries, no fallback model;
  * the key is sent only in the Authorization header, only to the fixed host below, and redirects are refused;
  * only free models (id ends in ":free") are allowed. A free id cannot be billed, so the zero-spend rule is enforced
    here and not by the operator's say-so. Set OPENROUTER_ALLOW_PAID=1 to accept charges deliberately.
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request

from .common import ProviderError, ProviderResult

ID = "openrouter"
LABEL = "Nemotron"
PROVIDER = "openrouter-chat-completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl:free"   # the only free Nemotron that supports structured JSON output (checked 2026-12-16)
MODEL = os.environ.get("OPENROUTER_MODEL", "").strip() or DEFAULT_MODEL
TIER_NOTE = "Free model on OpenRouter (id ends in :free); the app refuses non-free models unless explicitly allowed"
HOST = "https://openrouter.ai"
KEY_ENV = "OPENROUTER_API_KEY"
ALLOW_PAID_ENV = "OPENROUTER_ALLOW_PAID"
TIMEOUT_S = 180
MAX_RESPONSE_BYTES = 4_000_000
MAX_REQUEST_BYTES = 400_000
GENERATION_LIMITS = {"max_tokens": 32768, "temperature": 0}

# OpenAI-style strict structured output accepts this subset; the full schema is still checked locally afterwards.
_SCHEMA_KEYS = {"type", "description", "properties", "required", "additionalProperties", "enum", "items", "anyOf"}


def is_free(model: str = "") -> bool:
    return (model or MODEL).endswith(":free")


def status() -> dict:
    """Configuration gate. Says whether a live call is allowed; it makes no network call."""
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return {"ready": False, "code": "missing_key", "message": f"{KEY_ENV} is not set on the server.",
                "action": f"Run `python -m app.setup openrouter` (or set {KEY_ENV} in the server's environment) and restart. "
                          "Never paste the key into this page or chat."}
    if not is_free() and os.environ.get(ALLOW_PAID_ENV, "").strip() != "1":
        return {"ready": False, "code": "paid_model_blocked",
                "message": f"{MODEL} is not a free model, so calls to it could be charged.",
                "action": f"Use a model whose id ends in ':free', or set {ALLOW_PAID_ENV}=1 to accept charges deliberately."}
    return {"ready": True, "code": "ready",
            "message": "Key set and the model is free (its id ends in :free), so it cannot be charged.", "action": ""}


def provider_schema(schema: dict) -> dict:
    """Reduce a JSON schema to the strict-mode subset."""
    out = {}
    for k, v in schema.items():
        if k not in _SCHEMA_KEYS:
            continue
        if k == "properties":
            out[k] = {name: provider_schema(sub) for name, sub in v.items()}
        elif k in ("items", "additionalProperties") and isinstance(v, dict):
            out[k] = provider_schema(v)
        elif k == "anyOf":
            out[k] = [provider_schema(x) for x in v]
        else:
            out[k] = v
    return out


def build_request(instructions: str, parts: list[str], schema: dict) -> dict:
    return {
        "model": MODEL,
        "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": "\n\n".join(parts)}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "connector_specification", "strict": True, "schema": provider_schema(schema)}},
        "provider": {"require_parameters": True},   # route only to hosts that really enforce the schema
        **GENERATION_LIMITS,
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):
        return None


def _urlopen(req, timeout):
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)


def _scrub(data: bytes, key: str) -> bytes:
    return data.replace(key.encode(), b"[REDACTED]") if key else data


def _message_of(raw: bytes) -> tuple[str, str]:
    try:
        err = json.loads(raw)["error"]
        return str(err.get("message", ""))[:600], str(err.get("code") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", ""


def _http_error(code: int, raw: bytes, elapsed: float) -> ProviderError:
    message, _ = _message_of(raw)
    detail = f"OpenRouter returned HTTP {code}" + (f": {message}" if message else ".")

    def e(kind, action):
        return ProviderError(kind, detail, action, http_status=code, raw=raw, elapsed_s=elapsed)

    if code == 401:
        return e("invalid_key", f"OpenRouter rejected the key. Check it at openrouter.ai/keys, update {KEY_ENV} and restart.")
    if code == 402:
        return e("billing_required", "OpenRouter says credits are required. This app only uses free models, so nothing was charged; "
                                     "check the model id and your key's limits.")
    if code == 403:
        return e("access_denied", "The key or model is not allowed to make this request. Check the key's settings at openrouter.ai/keys.")
    if code == 404:
        return e("model_unavailable", f"No host currently serves {MODEL} with structured output. Nothing was retried; try again later "
                                      "or pick another model with OPENROUTER_MODEL.")
    if code == 408:
        return e("timeout", "OpenRouter timed out. Nothing was retried; try again when ready.")
    if code == 429:
        return e("quota_exhausted", "Free models are rate limited (about 20 requests a minute and a daily cap). Nothing was retried: "
                                    "wait a little, then click again.")
    if code == 400:
        return e("request_rejected", "OpenRouter rejected the request (possibly the schema). The response is saved; this needs a code "
                                     "change, not a retry.")
    if code in (500, 502, 503, 504):
        return e("provider_unavailable", f"The host serving {MODEL} is overloaded or down ({code}). That is temporary and not caused by your "
                                         "key or this app. Nothing was retried automatically: wait a few minutes, then click again.")
    return e("provider_unavailable", "Temporary OpenRouter failure. Nothing was retried automatically; try again later.")


def _call(req, key: str, timeout: float, opener, limit: int = MAX_RESPONSE_BYTES) -> tuple[bytes, float]:
    started = time.perf_counter()
    try:
        with opener(req, timeout=timeout) as resp:
            raw = _scrub(resp.read(limit + 1), key)
    except urllib.error.HTTPError as exc:
        try:
            body = _scrub(exc.read(limit), key)
        except (OSError, http.client.HTTPException):
            body = b""
        raise _http_error(exc.code, body, round(time.perf_counter() - started, 2)) from None
    except (OSError, http.client.HTTPException) as exc:
        elapsed = round(time.perf_counter() - started, 2)
        reason = getattr(exc, "reason", exc)
        if isinstance(exc, (TimeoutError, socket.timeout)) or isinstance(reason, (TimeoutError, socket.timeout)):
            raise ProviderError("timeout", f"No complete answer from OpenRouter within {timeout:g} s.",
                                "The attempt may still have used quota. Nothing was retried; try again when ready.", elapsed_s=elapsed) from None
        raise ProviderError("network_error", f"Could not reach OpenRouter ({type(reason).__name__}).",
                            "Check the server's internet connection, then try again.", elapsed_s=elapsed) from None
    elapsed = round(time.perf_counter() - started, 2)
    if len(raw) > limit:
        raise ProviderError("malformed_response", "OpenRouter's response exceeded the size limit.", "Generate again.", raw=raw, elapsed_s=elapsed)
    return raw, elapsed


def _call_with_deadline(req, key: str, deadline: float, opener, limit: int = MAX_RESPONSE_BYTES) -> tuple[bytes, float]:
    """`_call` with a hard overall deadline. OpenRouter holds long requests open with keep-alive bytes, which reset a socket
    timeout again and again, so the per-read timeout alone would never fire. The worker is abandoned on timeout; it is a daemon
    thread and ends when the host finally answers or the connection drops."""
    box: dict = {}

    def work():
        try:
            box["ok"] = _call(req, key, deadline, opener, limit)
        except BaseException as exc:  # noqa: BLE001 - re-raised below, in the caller's thread
            box["err"] = exc

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(deadline)
    if worker.is_alive():
        raise ProviderError("timeout", f"No complete answer from OpenRouter within {deadline:g} s.",
                            "The host may still be working on it and may have used free quota. Nothing was retried: try again when ready, "
                            "or pick the other model.", elapsed_s=round(deadline, 2))
    if "err" in box:
        raise box["err"]
    return box["ok"]


def _usage(body: dict) -> dict | None:
    """Normalise to the keys the UI already shows (prompt / output / thinking tokens) and keep the reported cost."""
    u = body.get("usage")
    if not isinstance(u, dict):
        return None
    reasoning = ((u.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0
    completion = u.get("completion_tokens") or 0
    return {"promptTokenCount": u.get("prompt_tokens"), "candidatesTokenCount": max(0, completion - reasoning),
            "thoughtsTokenCount": reasoning, "totalTokenCount": u.get("total_tokens"), "cost": u.get("cost")}


def generate(instructions: str, parts: list[str], schema: dict, *, opener=_urlopen, timeout: float = TIMEOUT_S) -> ProviderResult:
    """Exactly one request. Refuses to run unless status() is ready."""
    gate = status()
    if not gate["ready"]:
        raise ProviderError(gate["code"], gate["message"], gate["action"])
    key = os.environ[KEY_ENV].strip()
    data = json.dumps(build_request(instructions, parts, schema)).encode()
    if len(data) > MAX_REQUEST_BYTES:
        raise ProviderError("request_too_large", f"Request is {len(data)} bytes (limit {MAX_REQUEST_BYTES}).", "Reduce the documentation set.")
    req = urllib.request.Request(f"{HOST}/api/v1/chat/completions", data=data, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    raw, elapsed = _call_with_deadline(req, key, timeout, opener)

    def bad(code, message, action="The raw output is saved with this attempt. Generate again for a separate attempt.", meta=None):
        return ProviderError(code, message, action, http_status=200, raw=raw, elapsed_s=elapsed, meta=meta)

    try:
        body = json.loads(raw)
    except ValueError:
        raise bad("malformed_response", "OpenRouter's HTTP response was not valid JSON.") from None
    if not isinstance(body, dict):
        raise bad("malformed_response", "OpenRouter's HTTP response had an unexpected shape.")
    meta = {"model_returned": body.get("model"), "response_id": body.get("id"), "usage": _usage(body), "finish_reason": None}
    if isinstance(body.get("error"), dict):   # an error delivered inside a 200 response
        err = _http_error(int(body["error"].get("code") or 502), raw, elapsed)
        err.meta = meta
        raise err
    try:
        choice = body["choices"][0]
        meta["finish_reason"] = choice.get("finish_reason")
        out = choice["message"].get("content") or ""
    except (KeyError, IndexError, TypeError, AttributeError):
        raise bad("malformed_response", "OpenRouter returned no usable choice.", meta=meta) from None
    if meta["finish_reason"] == "length":
        raise bad("truncated", "The model's output hit the token limit and is incomplete.", meta=meta)
    if meta["finish_reason"] not in ("stop", None) or not out:
        raise bad("blocked", f"The model stopped without a complete answer ({meta['finish_reason']}).", meta=meta)
    return ProviderResult(out, raw, elapsed, meta)


def check_model(*, opener=_urlopen) -> dict:
    """Read-only lookup: confirms the key works and the model exists with structured output. Generates nothing."""
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        gate = status()
        raise ProviderError(gate["code"], gate["message"], gate["action"])
    auth = {"Authorization": f"Bearer {key}"}
    raw, _ = _call(urllib.request.Request(f"{HOST}/api/v1/key", headers=auth), key, 20, opener)
    models, _ = _call(urllib.request.Request(f"{HOST}/api/v1/models"), key, 30, opener, limit=8_000_000)
    try:
        info = json.loads(raw).get("data", {})
        listing = next((m for m in json.loads(models)["data"] if m["id"] == MODEL), None)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ProviderError("malformed_response", "OpenRouter returned an unexpected shape.", "Try again.", raw=raw) from None
    return {"model": MODEL, "listed": listing is not None, "free": is_free(),
            "structured_outputs": bool(listing and "structured_outputs" in (listing.get("supported_parameters") or [])),
            "context_length": listing and listing.get("context_length"),
            "key_is_free_tier": info.get("is_free_tier"), "usage": info.get("usage")}


if __name__ == "__main__":  # python -m builder.providers.openrouter
    print("gate:", json.dumps(status(), indent=1))
    try:
        print("model:", json.dumps(check_model(), indent=1))
    except ProviderError as err:
        print("model check:", json.dumps(err.to_dict(), indent=1))
