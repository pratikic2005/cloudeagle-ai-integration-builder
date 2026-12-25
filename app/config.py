"""Server settings, read once from the environment (and `.env`, via the builder package).

Local use needs none of these. A hosted deployment sets HOST=0.0.0.0 (the Dockerfile does) and should either turn on
Auth0 sign-in (see docs/AUTH0.md) or set APP_PASSWORD, so strangers cannot spend the free model quota.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
AUTH0_KEYS = ("AUTH0_DOMAIN", "AUTH0_CLIENT_ID", "AUTH0_CLIENT_SECRET", "AUTH_SECRET", "APP_BASE_URL")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def _int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    password: str = ""                 # optional HTTP Basic password for the whole app (any username)
    live_per_hour: int = 10            # server-wide cap on live Gemini generations; 0 = unlimited
    session_ttl_s: int = 2 * 60 * 60   # idle visitor sessions are dropped after this long
    max_sessions: int = 200
    live_per_user_hour: int = 3        # per signed-in person (Auth0 only), on top of the server-wide cap; 0 = unlimited
    auth0_domain: str = ""             # e.g. your-tenant.us.auth0.com
    auth0_client_id: str = ""
    auth0_client_secret: str = ""
    auth_secret: str = ""              # signs the sign-in cookie; long and random
    base_url: str = ""                 # public address of this app, e.g. https://cloudeagle-omega.vercel.app

    @property
    def auth0_problems(self) -> list[str]:
        """Empty when Auth0 is fully and validly configured (or not configured at all)."""
        values = {"AUTH0_DOMAIN": self.auth0_domain, "AUTH0_CLIENT_ID": self.auth0_client_id,
                  "AUTH0_CLIENT_SECRET": self.auth0_client_secret, "AUTH_SECRET": self.auth_secret, "APP_BASE_URL": self.base_url}
        if not any(values.values()):
            return []
        problems = [f"{k} is not set" for k, v in values.items() if not v]
        if self.auth0_domain and not DOMAIN_RE.match(self.auth0_domain):
            problems.append("AUTH0_DOMAIN must be a host name such as your-tenant.us.auth0.com")
        if self.auth_secret and len(self.auth_secret) < 32:
            problems.append("AUTH_SECRET must be at least 32 characters")
        if self.base_url and not re.match(r"^https?://[^/\s]+$", self.base_url):
            problems.append("APP_BASE_URL must look like https://your-app.example.com (no path, no trailing slash)")
        return problems

    @property
    def auth_mode(self) -> str:
        """auth0 (sign-in required), broken (Auth0 partly configured: everything is refused), password, or none."""
        if self.auth0_problems:
            return "broken"
        if self.auth0_domain:
            return "auth0"
        return "password" if self.password else "none"

    @property
    def local_only(self) -> bool:
        """Bound to this machine only: Host headers are then restricted to localhost names (DNS-rebinding guard)."""
        return self.host in LOOPBACK_HOSTS

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(host=os.environ.get("HOST", "").strip() or cls.host,
                   port=_int("PORT", cls.port),
                   password=os.environ.get("APP_PASSWORD", ""),
                   live_per_hour=_int("LIVE_GENERATIONS_PER_HOUR", cls.live_per_hour),
                   session_ttl_s=_int("SESSION_TTL_MINUTES", cls.session_ttl_s // 60) * 60,
                   max_sessions=_int("MAX_SESSIONS", cls.max_sessions),
                   live_per_user_hour=_int("LIVE_GENERATIONS_PER_USER_PER_HOUR", cls.live_per_user_hour),
                   auth0_domain=os.environ.get("AUTH0_DOMAIN", "").strip().lower().removeprefix("https://").rstrip("/"),
                   auth0_client_id=os.environ.get("AUTH0_CLIENT_ID", "").strip(),
                   auth0_client_secret=os.environ.get("AUTH0_CLIENT_SECRET", "").strip(),
                   auth_secret=os.environ.get("AUTH_SECRET", "").strip(),
                   base_url=os.environ.get("APP_BASE_URL", "").strip().rstrip("/"))
