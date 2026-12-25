"""Types shared by every model-provider adapter.

An adapter is a module that exposes: ID, LABEL, PROVIDER, MODEL, TIER_NOTE, status(), build_request(), generate()
and check_model(). Adapters know nothing about connectors; they turn (instructions, text parts, JSON schema) into one
request and return the model's raw JSON text.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class ProviderError(Exception):
    """One failed attempt. `code` is stable for the UI; `action` tells the operator what to do."""

    def __init__(self, code: str, message: str, action: str, *, http_status: int | None = None,
                 raw: bytes = b"", elapsed_s: float | None = None, meta: dict | None = None):
        super().__init__(message)
        self.code, self.action, self.http_status = code, action, http_status
        self.raw, self.elapsed_s, self.meta = raw, elapsed_s, meta or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": str(self), "action": self.action, "http_status": self.http_status}


@dataclass
class ProviderResult:
    text: str
    raw: bytes
    elapsed_s: float
    meta: dict = field(default_factory=dict)
