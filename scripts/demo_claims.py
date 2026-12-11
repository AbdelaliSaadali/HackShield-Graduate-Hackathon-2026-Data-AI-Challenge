"""Submit the four official synthetic claims through the local API."""

from __future__ import annotations

import argparse
import json
import os
import sys
from getpass import getpass
from urllib.parse import urlsplit

import httpx

from app.intake.fixtures import load_claims, resolve_attachments
from app.paths import SYNTHETIC_DIR


def is_loopback_url(value: str) -> bool:
    url = urlsplit(value)
    return (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            and url.username is None and not url.path.rstrip("/") and not url.query and not url.fragment)


def submit_official(api: str, username: str, password: str) -> None:
    claims = SYNTHETIC_DIR / "claims.json"
    with httpx.Client(base_url=api, timeout=10, trust_env=False) as client:
        auth = client.post("/auth/token", json={"username": username, "password": password})
        auth.raise_for_status()
        client.headers["Authorization"] = f"Bearer {auth.json()['access_token']}"
        try:
            for claim in load_claims(claims):
                claim_id = claim["claim_id"]
                files = [("attachments", (name, content)) for name, content in resolve_attachments(claims, claim)]
                response = client.post("/claims", data={"claim": json.dumps(claim)}, files=files,
                                       headers={"Idempotency-Key": f"vericlaim-fixtures-{claim_id}-v1"})
                response.raise_for_status()
                print(f"{claim_id}: {response.json()['status']}")
        finally:
            client.post("/auth/logout")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    port = int(os.environ.get("VERICLAIM_API_PORT", "8000"))
    parser.add_argument("--api", default=f"http://127.0.0.1:{port}")
    parser.add_argument("--username", default="demo-submitter")
    args = parser.parse_args()
    if not is_loopback_url(args.api):
        parser.error("use a loopback HTTP API URL")
    try:
        submit_official(args.api, args.username, getpass(f"Password for {args.username}: "))
    except httpx.HTTPStatusError as exc:
        error = exc.response.json().get("error", {})
        print(f"Demo setup stopped (HTTP {exc.response.status_code}, {error.get('code', 'request failed')}). "
              f"{error.get('message', '')}", file=sys.stderr)
        return 1
    except httpx.RequestError:
        print("Could not reach the local API. Keep make dev running and retry.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
