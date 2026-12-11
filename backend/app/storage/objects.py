"""Private raw-artifact store (local filesystem stand-in for S3-compatible storage).

Keys are server-generated (`<claim_id>/<artifact_id>`), never derived from client filenames. Files are
written once (O_EXCL), mode 0600, and verified by SHA-256 on every read. Nothing here is reachable
from the arbiter process.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

_KEY = re.compile(r"^CLM-[A-Z0-9-]{1,40}/art-[0-9a-f]{16}$")


class ObjectIntegrityError(RuntimeError):
    pass


class ObjectStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    @staticmethod
    def key_for(claim_id: str, artifact_id: str) -> str:
        key = f"{claim_id}/{artifact_id}"
        if not _KEY.fullmatch(key):
            raise ValueError("invalid object key")
        return key

    def _path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError("invalid object key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("object key escapes the store")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            if hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(data).digest():
                raise ObjectIntegrityError("object already exists with different content") from None
            return  # idempotent re-put of identical bytes
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)

    def get(self, key: str, expected_sha256: str) -> bytes:
        data = self._path(key).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ObjectIntegrityError("stored artifact does not match its recorded hash")
        return data
