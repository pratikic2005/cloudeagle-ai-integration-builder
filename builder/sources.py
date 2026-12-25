"""Documentation ingestion: allowlisted retrieval, bounded fetch, chunking with evidence IDs.

Generic across vendors. Vendor-specific inputs (allowed hosts, page list) come from vendors/<vendor>.json.
Docs are treated as untrusted data: they are only ever split into text chunks, never executed or
interpreted as instructions.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FETCH_TIMEOUT_S = 10
MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3
USER_AGENT = "integration-builder-prototype/0.1"


class SourceError(Exception):
    pass


def load_vendor(vendor: str) -> dict:
    if not re.fullmatch(r"[a-z0-9_]+", vendor or ""):
        raise SourceError("invalid vendor id")
    path = ROOT / "vendors" / f"{vendor}.json"
    if not path.exists():
        raise SourceError(f"unsupported vendor: {vendor}")
    return json.loads(path.read_text(encoding="utf-8"))


def check_url_allowed(url: str, allowed_hosts: list[str]) -> str:
    """Return the normalised URL if it is https on an allowlisted host, else raise."""
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except ValueError as exc:
        raise SourceError(f"unparseable URL: {exc}") from exc
    if parts.scheme != "https":
        raise SourceError("only https documentation URLs are accepted")
    host = (parts.hostname or "").lower()
    if host not in allowed_hosts:
        raise SourceError(f"host '{host}' is not an approved documentation source for this demo "
                          f"(allowed: {', '.join(allowed_hosts)})")
    if parts.username or parts.password or (parts.port not in (None, 443)):
        raise SourceError("credentials or non-standard ports in documentation URLs are not accepted")
    return urllib.parse.urlunsplit(("https", host, parts.path, parts.query, ""))


def vendor_status(vendor: str) -> dict:
    """Whether a vendor can be used end to end, and if not, what is missing. Never raises for a broken profile."""
    from .catalog import profile_problems  # local import: catalog has no dependency on this module
    try:
        profile = load_vendor(vendor)
    except (SourceError, ValueError, OSError) as exc:
        return {"vendor": vendor, "display_name": vendor, "allowed_doc_hosts": [], "ready": False, "missing": [f"profile unreadable: {exc}"]}
    missing = [f"profile {p}" for p in profile_problems(profile)]
    if not snapshot_path(vendor).exists():
        missing.append(f"no saved documentation (run: python -m builder.sources {vendor})")
    fixture = ROOT / "fixtures" / vendor
    if not ((fixture / "synthetic_org.json").exists() and (fixture / "scenarios.json").exists()):
        missing.append(f"no test fixture (fixtures/{vendor}/synthetic_org.json and scenarios.json)")
    return {"vendor": vendor, "display_name": profile.get("display_name", vendor),
            "allowed_doc_hosts": profile.get("allowed_doc_hosts", []), "supplied_source": profile.get("supplied_source", ""),
            "datasets": [d.get("label", k) for k, d in (profile.get("datasets") or {}).items()],
            "ready": not missing, "missing": missing}


def list_vendors() -> list[dict]:
    """Every vendor profile in vendors/, ready ones first."""
    rows = [vendor_status(path.stem) for path in sorted((ROOT / "vendors").glob("*.json"))]
    return sorted(rows, key=lambda r: not r["ready"])


def vendor_for_url(url: str) -> str | None:
    """Map a supplied documentation URL to a supported vendor profile, if any."""
    for path in sorted((ROOT / "vendors").glob("*.json")):
        try:
            profile = json.loads(path.read_text(encoding="utf-8"))
            check_url_allowed(url, profile["allowed_doc_hosts"])
            return profile["vendor"]
        except (SourceError, ValueError, KeyError, OSError):
            continue
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # we follow redirects manually so every hop is re-validated


def fetch_bounded(url: str, allowed_hosts: list[str]) -> tuple[str, bytes, str]:
    """GET a URL with allowlist checks on every redirect hop, timeout and size cap.

    Returns (final_url, body, content_type).
    """
    opener = urllib.request.build_opener(_NoRedirect)
    current = check_url_allowed(url, allowed_hosts)
    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(current, headers={"User-Agent": USER_AGENT, "Accept": "text/markdown, text/plain"})
        try:
            resp = opener.open(req, timeout=FETCH_TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = exc.headers.get("Location", "")
                current = check_url_allowed(urllib.parse.urljoin(current, location), allowed_hosts)
                continue
            raise SourceError(f"HTTP {exc.code} fetching {current}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise SourceError(f"network error fetching {current}: {exc}") from exc
        with resp:
            body = resp.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise SourceError(f"response exceeds {MAX_BYTES} bytes: {current}")
            return current, body, resp.headers.get("Content-Type", "")
    raise SourceError("too many redirects")


_HEADING = re.compile(r"^(#{1,3})\s+(.*\S)\s*$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "section"


def chunk_markdown(doc_key: str, url: str, text: str) -> list[dict]:
    """Split a Markdown page into heading-scoped chunks with stable evidence IDs.

    Drops the site-navigation preamble (YAML front matter, a 'Source:' line and leading '>' lines) and the
    'Examples' section, which contains SDK sample code in several languages (noise for the model, and code we never run).
    Front matter can carry site metadata and notes addressed to AI tools; neither is API documentation.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is not None:
            lines = lines[end + 1:]
    while lines and (lines[0].startswith(">") or not lines[0].strip() or lines[0].startswith("Source: ")):
        lines.pop(0)
    chunks: list[dict] = []
    seen: dict[str, int] = {}
    current = {"heading": "(preamble)", "level": 0, "lines": []}
    skipping = False

    def flush():
        body = "\n".join(current["lines"]).strip()
        if body or current["level"]:
            base = _slug(current["heading"])
            n = seen.get(base, 0) + 1
            seen[base] = n
            cid = f"{doc_key}#{base}" + (f"-{n}" if n > 1 else "")
            chunks.append({"id": cid, "doc": doc_key, "url": url, "heading": current["heading"],
                           "text": (("#" * current["level"] + " " + current["heading"] + "\n") if current["level"] else "") + body})

    for line in lines:
        m = _HEADING.match(line)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            if not skipping:
                flush()
            if level <= 2:
                skipping = title.lower() in ("examples", "sdk code")
            current = {"heading": title, "level": level, "lines": []}
            if skipping:
                current["level"] = 0
        elif not skipping:
            current["lines"].append(line)
    if not skipping:
        flush()
    return [c for c in chunks if c["text"].strip()]


def build_snapshot(vendor: str, fetch=fetch_bounded) -> dict:
    """Live retrieval of the vendor's curated official page set → snapshot dict."""
    profile = load_vendor(vendor)
    retrieved_at = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
    pages, chunks, raw = [], [], {}
    for page in profile["pages"]:
        final_url, body, ctype = fetch(page["url"], profile["allowed_doc_hosts"])
        text = body.decode("utf-8", errors="replace")
        if "<html" in text[:500].lower():
            raise SourceError(f"expected Markdown but received HTML from {final_url}")
        pages.append({"key": page["key"], "url": page["url"], "final_url": final_url,
                      "content_type": ctype, "bytes": len(body),
                      "sha256": hashlib.sha256(body).hexdigest(), "retrieved_at": retrieved_at})
        chunks.extend(chunk_markdown(page["key"], page["url"], text))
        raw[page["key"]] = text
    return {"vendor": vendor, "method": "HTTPS GET of official per-page Markdown (<page>.md)",
            "retrieved_at": retrieved_at, "pages": pages, "chunks": chunks, "_raw": raw}


def snapshot_path(vendor: str) -> Path:
    return ROOT / "sources" / vendor / "snapshot.json"


def load_snapshot(vendor: str) -> dict:
    return json.loads(snapshot_path(vendor).read_text(encoding="utf-8"))


def evidence_pack(snapshot: dict, excluded_ids: list[str] | None = None) -> list[dict]:
    excluded = set(excluded_ids or [])
    return [c for c in snapshot["chunks"] if c["id"] not in excluded]


def pack_hash(chunks: list[dict]) -> str:
    h = hashlib.sha256()
    for c in chunks:
        h.update(c["id"].encode())
        h.update(b"\0")
        h.update(c["text"].encode())
        h.update(b"\0")
    return h.hexdigest()


def compare_to_snapshot(live: dict, captured: dict) -> list[dict]:
    cap = {p["key"]: p for p in captured["pages"]}
    out = []
    for p in live["pages"]:
        old = cap.get(p["key"])
        out.append({"key": p["key"], "url": p["url"],
                    "status": "unchanged" if old and old["sha256"] == p["sha256"] else ("changed" if old else "new")})
    return out


if __name__ == "__main__":  # python -m builder.sources calendly  → refresh captured snapshot
    import sys
    v = sys.argv[1] if len(sys.argv) > 1 else "calendly"
    snap = build_snapshot(v)
    raw_dir = snapshot_path(v).parent / "pages"
    raw_dir.mkdir(parents=True, exist_ok=True)
    for key, text in snap.pop("_raw").items():  # verbatim official page text, for provenance/re-chunking
        (raw_dir / f"{key}.md").write_text(text, encoding="utf-8", newline="")
    snapshot_path(v).write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {snapshot_path(v)}: {len(snap['pages'])} pages, {len(snap['chunks'])} chunks")
