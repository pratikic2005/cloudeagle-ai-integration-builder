"""Model providers. Each adapter is a module with the same small surface (see common.py).

Imports are lazy so `python -m builder.providers.<name>` runs an adapter without importing it twice.
"""
DEFAULT = "gemini"


def registry() -> dict:
    from . import gemini, openrouter
    return {gemini.ID: gemini, openrouter.ID: openrouter}


def get(provider_id: str):
    try:
        return registry()[provider_id]
    except KeyError:
        raise ValueError(f"unknown provider {provider_id!r}") from None
