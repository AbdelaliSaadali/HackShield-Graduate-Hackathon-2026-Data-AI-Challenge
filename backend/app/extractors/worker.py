"""Child-process entry point: `python -I -m app.extractors.worker`.

Reads one JSON job on stdin, writes one EvidenceProposal JSON on stdout. Imports every extractor
dependency first, then denies file/network/process capabilities before touching the content.
"""

from __future__ import annotations

import base64
import json
import sys

from .base import ExtractionContext
from .runner import build_extractor


def main() -> int:
    job = json.loads(sys.stdin.buffer.read())
    ctx = ExtractionContext.model_validate({**job["context"], "content": base64.b64decode(job["content_b64"])})
    # Options and model loading (file reads, hash pinning) happen BEFORE the lockdown below.
    extractor = build_extractor(job["extractor"], job.get("options") or {})
    # Pre-import lazily loaded parser modules, then lock down.
    if ctx.artifact.media_type == "application/pdf":
        import pypdf  # noqa: F401
        import pypdf._crypt_providers  # noqa: F401
    if ctx.artifact.media_type in ("image/png", "image/jpeg"):
        from PIL import JpegImagePlugin, PngImagePlugin  # noqa: F401
    from ..sandbox import deny_capabilities

    deny_capabilities(allow_imports=True)
    proposal = extractor.extract(ctx)
    sys.stdout.write(proposal.model_dump_json())
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
