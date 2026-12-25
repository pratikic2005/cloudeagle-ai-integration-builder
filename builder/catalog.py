"""Dataset catalog and context tokens, read from the vendor profile (vendors/<vendor>.json).

The profile is reviewed configuration, not model output: it defines what each requestable dataset means and which
output fields are required. The model maps those outputs onto the vendor's documented endpoints; it does not get to
redefine them. Nothing in this module knows about any particular vendor.
"""
from __future__ import annotations

import re
import urllib.parse

HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,63}$")
HEADER_VALUE = re.compile(r"^[A-Za-z0-9._:/=+-]{1,128}$")

# Placeholders every vendor gets. Their values are supplied by the runtime, never the model.
WINDOW_TOKENS = {
    "{window_start}": "Start of the requested UTC window (ISO 8601)",
    "{window_end}": "End of the requested UTC window (ISO 8601)",
}
CONTEXT_DESCRIPTION = "Resolved at run time from a documented context call"

# What a profile must define before the builder offers it. Optional keys have generic defaults.
REQUIRED_KEYS = ("vendor", "display_name", "allowed_doc_hosts", "api_base_url", "secret_ref", "pages",
                 "approved_read_endpoints", "endpoint_scopes", "datasets", "credential_presets")
OUTPUT_KEYS = ("label", "admin_description", "meaning", "required_outputs", "optional_outputs")


def datasets_for(profile: dict) -> dict:
    """The vendor's requestable datasets, in display order."""
    return profile["datasets"]


def context_tokens(profile: dict) -> dict:
    """Query-value placeholders for this vendor: one per documented context value, then the time window."""
    tokens = {"{" + name + "}": CONTEXT_DESCRIPTION for name in profile.get("context_values", {})}
    return {**tokens, **WINDOW_TOKENS}


def evidence_forms(profile: dict) -> tuple[str, ...]:
    """How a name may appear in cited documentation to count as evidence.

    backtick : `name`   (reference pages that list fields and parameters in code spans)
    json_key : "name":  (reference pages that document responses only through a JSON example)
    yaml_key :  name:   (reference pages that document responses in an embedded OpenAPI YAML block; the leading space
                         keeps `user_email:` from counting as `email:`)
    """
    return tuple(profile.get("evidence_forms", ["backtick"]))


def name_needles(profile: dict, name: str) -> list[str]:
    forms = {"backtick": f"`{name}`", "json_key": f'"{name}":', "yaml_key": f" {name}:"}
    return [forms[f] for f in evidence_forms(profile)]


def endpoint_forms(profile: dict) -> tuple[str, ...]:
    """How an endpoint may be documented to count as evidence.

    full_url     : GET https://api.example.com/v1/things   (the method and the full URL, as most reference pages show it)
    openapi_path : get /v1/things                           (an OpenAPI operation: the method and the path below the host)
    """
    return tuple(profile.get("endpoint_forms", ["full_url"]))


def endpoint_documented(profile: dict, method: str, path: str, text: str) -> bool:
    """True when `text` documents this endpoint in one of the vendor's allowed forms."""
    base = profile["api_base_url"]
    low = text.lower()
    for form in endpoint_forms(profile):
        if form == "full_url" and f"{method} {base}{path}".lower() in low:
            return True
        if form == "openapi_path":  # a path must end at a boundary, so '/v1/users' is not proven by '/v1/users/me'
            server_path = urllib.parse.urlsplit(base).path.rstrip("/")
            if re.search(rf"(?<![\w/]){re.escape(f'{method} {server_path}{path}'.lower())}(?![\w/{{.-])", low):
                return True
    return False


def endpoint_needle(profile: dict, method: str, path: str) -> str:
    if endpoint_forms(profile)[0] == "openapi_path":
        return f"{method.lower()} {urllib.parse.urlsplit(profile['api_base_url']).path.rstrip('/')}{path}"
    return f"{method} {profile['api_base_url']}{path}"


def per_dataset_records(profile: dict) -> bool:
    """True when each endpoint returns its records under its own key (e.g. 'members', 'channels')."""
    return profile.get("records_field") == "per_dataset"


def records_field(spec: dict, dataset: dict) -> str | None:
    return dataset.get("records_field") or spec["pagination"].get("records_field")


def profile_problems(profile: dict) -> list[str]:
    """What is missing or inconsistent in a vendor profile. Empty means the profile is complete."""
    problems = [f"missing '{k}'" for k in REQUIRED_KEYS if k not in profile]
    if problems:
        return problems
    if not profile["datasets"]:
        problems.append("no datasets defined")
    for name, d in profile["datasets"].items():
        problems += [f"dataset '{name}' is missing '{k}'" for k in OUTPUT_KEYS if k not in d]
    if "full" not in profile["credential_presets"]:
        problems.append("credential_presets must include 'full'")
    for endpoint in profile["approved_read_endpoints"]:
        if not endpoint.startswith("GET /"):
            problems.append(f"endpoint '{endpoint}' is not a GET")
        if endpoint not in profile["endpoint_scopes"]:
            problems.append(f"endpoint '{endpoint}' has no scope in endpoint_scopes")
    unknown = set(evidence_forms(profile)) - {"backtick", "json_key", "yaml_key"}
    if unknown:
        problems.append(f"unknown evidence_forms: {', '.join(sorted(unknown))}")
    unknown = set(endpoint_forms(profile)) - {"full_url", "openapi_path"}
    if unknown or not endpoint_forms(profile):
        problems.append(f"unknown endpoint_forms: {', '.join(sorted(unknown)) or '(empty)'}")
    for name, value in profile.get("static_headers", {}).items():  # rendered into code: plain tokens only, never auth
        if not (HEADER_NAME.match(name) and HEADER_VALUE.match(str(value))) or name.lower() in ("authorization", "cookie", "host"):
            problems.append(f"static header '{name}' is not allowed")
    return problems
