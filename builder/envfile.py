"""Minimal `.env` loader (standard library only).

Reads KEY=VALUE lines from the project's `.env` into os.environ. Variables that are already set in the real
environment always win, so a host's own settings (Render, Docker, CI) are never overridden by a stray file.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / ".env"


def parse(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif value.startswith("#"):
            value = ""
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def load_dotenv(path: Path = DEFAULT_PATH) -> list[str]:
    """Apply `path` to os.environ without overriding existing variables. Returns the names that were set."""
    try:
        values = parse(path.read_text(encoding="utf-8"))
    except OSError:
        return []
    applied = []
    for key, value in values.items():
        if key not in os.environ:
            os.environ[key] = value
            applied.append(key)
    return applied
