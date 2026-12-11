"""Runtime settings from environment variables, with `.env` as a local-development fallback.

Secrets are never logged or returned by the API. Missing DATABASE_URL is a configuration error
for the API and worker; the offline CLI (M1) does not need it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .paths import REPO_ROOT


def _dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


@dataclass(frozen=True)
class Settings:
    database_url: str | None = field(repr=False)  # contains credentials: never printed
    object_store_root: Path
    token_ttl_minutes: int
    max_job_attempts: int
    job_lease_seconds: int
    retry_backoff_seconds: tuple[int, ...]
    login_max_failures: int
    lockout_minutes: int
    max_request_mib: int
    rate_limit_per_minute: int

    @classmethod
    def load(cls, env: dict[str, str] | None = None) -> Settings:
        merged = {**_dotenv(REPO_ROOT / ".env"), **os.environ, **(env or {})}

        def num(key: str, default: int) -> int:
            return int(merged.get(key, default))

        return cls(
            database_url=merged.get("DATABASE_URL"),
            object_store_root=Path(merged.get("OBJECT_STORE_ROOT", REPO_ROOT / "var" / "object-store")),
            token_ttl_minutes=num("TOKEN_TTL_MINUTES", 60),
            max_job_attempts=num("MAX_JOB_ATTEMPTS", 3),
            job_lease_seconds=num("JOB_LEASE_SECONDS", 120),
            retry_backoff_seconds=tuple(int(x) for x in merged.get("RETRY_BACKOFF_SECONDS", "2,10,30").split(",")),
            login_max_failures=num("LOGIN_MAX_FAILURES", 5),
            lockout_minutes=num("LOCKOUT_MINUTES", 15),
            max_request_mib=num("MAX_CLAIM_UPLOAD_MIB", 50),
            rate_limit_per_minute=num("RATE_LIMIT_PER_MINUTE", 60),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.load()
