"""Isolated arbiter process: `python -I -m app.decision.arbiter_entry`.

Receives ONLY canonical snapshot bytes on stdin. Before reading them it denies file access to
anything except interpreter/library code, plus network and process creation (CT-004).
"""

from __future__ import annotations

import sys

from ..sandbox import deny_capabilities
from .arbiter import arbitrate_canonical


def main() -> int:
    deny_capabilities(allow_imports=True)
    canonical = sys.stdin.buffer.read()
    sys.stdout.write(arbitrate_canonical(canonical).model_dump_json())
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
