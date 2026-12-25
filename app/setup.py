"""One-time setup for live generation, per model provider:

    python -m app.setup               # Gemini
    python -m app.setup openrouter    # Nemotron through OpenRouter

Asks for the API key with a hidden prompt (or reuses the one already saved), saves it to `.env` (git-ignored) and checks
that it works. The check reads metadata and generates nothing.
"""
from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

from builder.envfile import DEFAULT_PATH
from builder.providers import gemini, openrouter


def write_env(path: Path, updates: dict[str, str]) -> None:
    """Set KEY=value lines in `path`, keeping every other line (comments, other settings) untouched."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pending = dict(updates)
    for i, line in enumerate(lines):
        name = line.partition("=")[0].strip().removeprefix("export ").strip()
        if name in pending:
            lines[i] = f"{name}={pending.pop(name)}"
    lines += [f"{name}={value}" for name, value in pending.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _read_key(env_name: str) -> str:
    """The saved key if the operator wants it, otherwise a new one from a hidden prompt."""
    saved = os.environ.get(env_name, "").strip()
    if saved and input(f"A key ending in ...{saved[-4:]} is already saved. Use it? [Y/n] ").strip().lower() in ("", "y", "yes"):
        return saved
    return getpass.getpass("Paste your API key (hidden, nothing is shown): ").strip()


def _valid(key: str) -> bool:
    return len(key) >= 20 and not any(c.isspace() for c in key)


def setup_gemini() -> int:
    print("Integration Builder: Gemini setup\n")
    print("1. You need a Gemini API key. Create one at https://aistudio.google.com/api-keys (free).")
    print("2. The key's own project must be on the Free Tier: in AI Studio > Projects, its Billing Tier reads")
    print("   'Set up billing' (no billing account attached). This app cannot check that for you.\n")
    key = _read_key(gemini.KEY_ENV)
    if not _valid(key):
        print("That does not look like an API key. Nothing was saved.")
        return 1
    if input("Is that key's project on the Free Tier with no billing account? [y/N] ").strip().lower() != "y":
        print("Nothing was saved. Check the project in AI Studio, or create a key in a project without billing.")
        return 1

    write_env(DEFAULT_PATH, {gemini.KEY_ENV: key, gemini.CONFIRM_ENV: key[-4:]})
    os.environ[gemini.KEY_ENV], os.environ[gemini.CONFIRM_ENV] = key, key[-4:]
    print(f"\nSaved to {DEFAULT_PATH} (never committed, never shown in the app).")
    try:
        info = gemini.check_model()
    except gemini.ProviderError as err:
        print(f"\nThe key was saved, but the model check failed ({err.code}): {err}\n  {err.action}")
        return 2
    print(f"Key works. {info.get('displayName') or info.get('name')} is available (input limit {info.get('inputTokenLimit')} tokens).")
    print("\nStart the app with:  python -m app.server --open")
    return 0


def setup_openrouter() -> int:
    print("Integration Builder: Nemotron (OpenRouter) setup\n")
    print(f"Create a key at https://openrouter.ai/keys. The app only calls free models (id ends in ':free'), which cannot be")
    print(f"charged, so there is nothing to confirm. It is currently set to {openrouter.MODEL}.\n")
    key = _read_key(openrouter.KEY_ENV)
    if not _valid(key):
        print("That does not look like an API key. Nothing was saved.")
        return 1
    write_env(DEFAULT_PATH, {openrouter.KEY_ENV: key})
    os.environ[openrouter.KEY_ENV] = key
    print(f"\nSaved to {DEFAULT_PATH} (never committed, never shown in the app).")
    try:
        info = openrouter.check_model()
    except openrouter.ProviderError as err:
        print(f"\nThe key was saved, but the check failed ({err.code}): {err}\n  {err.action}")
        return 2
    notes = [f"model {'is listed' if info['listed'] else 'is NOT listed'}", "free" if info["free"] else "NOT free",
             "supports structured output" if info["structured_outputs"] else "does NOT support structured output",
             "key is on the free tier" if info["key_is_free_tier"] else "key reports credits (still only free models are used)"]
    print("Key works: " + ", ".join(notes) + ".")
    print("\nStart the app with:  python -m app.server --open")
    return 0 if info["listed"] and info["free"] and info["structured_outputs"] else 2


PROVIDERS = {"gemini": setup_gemini, "openrouter": setup_openrouter}


def main(argv=()) -> int:
    choice = argv[0] if argv else "gemini"
    if choice not in PROVIDERS:
        print(f"Usage: python -m app.setup [{'|'.join(PROVIDERS)}]")
        return 1
    return PROVIDERS[choice]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
