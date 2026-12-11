"""Colab plumbing: survive disconnections, never leak credentials, record the environment.

Training writes to fast local disk (/content); a background thread mirrors finished files to Google Drive
atomically. After a disconnect, the notebook restores the Drive copy and resumes from the newest full
checkpoint. Nothing here prints or stores a credential.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

FULL_CKPT = re.compile(r"^(last|checkpoint_\d+)\.ckpt$")
MIRROR_PATTERNS = ("*.ckpt", "*.pth", "*.json", "*.csv", "*.txt", "*.log", "events.out.tfevents.*", "*.yaml")


# ----------------------------------------------------------------------------- files
def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: str | Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)


def atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".partial")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _ckpt_epoch(p: Path) -> int:
    m = re.match(r"checkpoint_(\d+)\.ckpt$", p.name)
    return int(m.group(1)) if m else -1


def prune_checkpoints(directory: Path, keep: int) -> list[str]:
    """Keep the newest `keep` periodic full checkpoints (checkpoint_<epoch>.ckpt); last.ckpt is never pruned."""
    periodic = sorted((p for p in Path(directory).rglob("checkpoint_*.ckpt")), key=_ckpt_epoch)
    gone = periodic[:-keep] if keep > 0 else periodic
    for p in gone:
        p.unlink(missing_ok=True)
    return [p.name for p in gone]


def find_resume_checkpoint(directory: str | Path) -> Path | None:
    """Newest complete full trainer checkpoint (restores optimizer + scheduler), or None."""
    cands = [p for p in Path(directory).rglob("*.ckpt") if FULL_CKPT.match(p.name) and p.stat().st_size > 0]
    return max(cands, key=lambda p: (p.stat().st_mtime, _ckpt_epoch(p))) if cands else None


class DriveMirror:
    """Copy files from `src` to `dst` once they stop changing (two scans, `settle` seconds apart)."""

    def __init__(self, src: str | Path, dst: str | Path, *, interval: float = 60.0, settle: float = 15.0,
                 keep_ckpts: int = 2, patterns: tuple[str, ...] = MIRROR_PATTERNS):
        self.src, self.dst = Path(src), Path(dst)
        self.interval, self.settle, self.keep, self.patterns = interval, settle, keep_ckpts, patterns
        self._seen: dict[Path, tuple[int, float, float]] = {}  # path -> (size, mtime, first time seen so)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.copied: list[str] = []
        self.errors: list[str] = []

    def scan(self, now: float | None = None, force: bool = False) -> None:
        now = time.time() if now is None else now
        for p in sorted(self.src.rglob("*")):
            if not p.is_file() or p.name.endswith(".partial"):
                continue
            if not any(fnmatch.fnmatch(p.name, pat) for pat in self.patterns):
                continue
            st = p.stat()
            key = (st.st_size, st.st_mtime)
            prev = self._seen.get(p)
            if prev is None or prev[:2] != key:
                self._seen[p] = (*key, now)
                if not force:
                    continue
            elif not force and now - prev[2] < self.settle:
                continue
            target = self.dst / p.relative_to(self.src)
            if target.exists() and target.stat().st_size == st.st_size and target.stat().st_mtime >= st.st_mtime:
                continue
            try:
                atomic_copy(p, target)
                self.copied.append(str(p.relative_to(self.src)))
            except OSError as exc:  # Drive hiccup: retry next scan
                self.errors.append(f"{p.name}: {type(exc).__name__}")
        if self.keep:
            prune_checkpoints(self.dst, self.keep)
            prune_checkpoints(self.src, self.keep)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.scan()

    def start(self) -> DriveMirror:
        self._thread = threading.Thread(target=self._run, name="drive-mirror", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.interval + 5)
        self.scan(force=True)  # final, complete copy


def restore(drive_dir: str | Path, local_dir: str | Path) -> int:
    """Copy a Drive run directory back to local disk (after a disconnect). Returns files copied."""
    drive_dir, local_dir = Path(drive_dir), Path(local_dir)
    n = 0
    if drive_dir.is_dir():
        for p in drive_dir.rglob("*"):
            if p.is_file() and not p.name.endswith(".partial"):
                t = local_dir / p.relative_to(drive_dir)
                if not t.exists() or t.stat().st_size != p.stat().st_size:
                    atomic_copy(p, t)
                    n += 1
    return n


def safe_extract_zip(archive: str | Path, dest: str | Path, *, max_bytes: int = 12 * 10**9,
                     max_files: int = 100_000) -> int:
    """Extract a zip refusing absolute paths, '..', symlinks, and archives over size/file limits."""
    dest = Path(dest).resolve()
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if len(infos) > max_files or sum(i.file_size for i in infos) > max_bytes:
            raise ValueError("archive exceeds the size or file-count limit")
        for i in infos:
            target = (dest / i.filename).resolve()
            is_link = (i.external_attr >> 16) & 0o170000 == 0o120000
            if i.filename.startswith(("/", "\\")) or dest not in (target, *target.parents) or is_link:
                raise ValueError(f"unsafe path in archive: {i.filename[:80]}")
        z.extractall(dest)
    return len(infos)


def tar_dir(src: str | Path, archive: str | Path) -> None:
    archive = Path(archive)
    tmp = archive.with_name(archive.name + ".partial")
    with tarfile.open(tmp, "w") as t:
        t.add(src, arcname=".")
    os.replace(tmp, archive)


def untar(archive: str | Path, dest: str | Path) -> None:
    Path(dest).mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as t:
        t.extractall(dest, filter="data")  # rejects absolute paths, '..', links outside dest, devices


# ----------------------------------------------------------------------------- config lock
def fingerprint(cfg: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()


def lock_config(path: str | Path, cfg: dict[str, Any]) -> str:
    """First run: store the config. Later runs (resume): refuse if any training parameter changed."""
    path = Path(path)
    fp = fingerprint(cfg)
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old["fingerprint"] != fp:
            diff = sorted(k for k in set(old["config"]) | set(cfg) if old["config"].get(k) != cfg.get(k))
            raise RuntimeError(f"this run directory was created with different settings ({', '.join(diff)}). "
                               "Use a new RUN_NAME, or restore the original settings to resume.")
    else:
        write_json(path, {"fingerprint": fp, "config": cfg, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    return fp


# ----------------------------------------------------------------------------- credentials
@contextlib.contextmanager
def kaggle_credentials() -> Iterator[str]:
    """Expose Kaggle credentials from Colab Secrets to kagglehub for the duration of a block only.

    Reads KAGGLE_USERNAME + KAGGLE_KEY (or KAGGLE_API_TOKEN) from the Colab Secrets panel. Values are never
    printed, logged, returned or written to disk, and are removed from the environment afterwards."""
    names = ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN")
    before = {k: os.environ.get(k) for k in names}
    found: dict[str, str] = {}
    try:
        from google.colab import userdata  # type: ignore[import-not-found]

        for k in names:
            try:
                v = userdata.get(k)
            except Exception:  # noqa: BLE001 - SecretNotFoundError / NotebookAccessError: treated as absent
                v = None
            if v:
                found[k] = v
    except ImportError:
        pass
    mode = "api_token" if "KAGGLE_API_TOKEN" in found else \
        "username_key" if {"KAGGLE_USERNAME", "KAGGLE_KEY"} <= set(found) else "none"
    try:
        os.environ.update(found)
        yield mode
    finally:
        for k in names:
            if before[k] is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = before[k]  # type: ignore[assignment]
        found.clear()


# ----------------------------------------------------------------------------- environment
def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_info() -> dict[str, Any]:
    q = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=csv,noheader"])
    if not q:
        return {"available": False}
    name, mem, driver, cap = (x.strip() for x in q.splitlines()[0].split(","))
    return {"available": True, "name": name, "memory": mem, "driver": driver, "compute_capability": cap}


def environment() -> dict[str, Any]:
    env: dict[str, Any] = {"python": sys.version.split()[0], "platform": platform.platform(),
                           "cpu_count": os.cpu_count(), "gpu": gpu_info()}
    for mod in ("torch", "torchvision", "rfdetr", "onnx", "onnxruntime", "numpy", "PIL", "pycocotools",
                "supervision", "pytorch_lightning", "lightning", "kagglehub"):
        try:
            m = __import__(mod)
            env[mod] = getattr(m, "__version__", "installed")
        except Exception:  # noqa: BLE001
            env[mod] = None
    try:
        import torch

        env["cuda"] = torch.version.cuda
        env["cudnn"] = torch.backends.cudnn.version()
    except Exception:  # noqa: BLE001
        pass
    with contextlib.suppress(OSError, ValueError):
        env["ram_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    return env


def pip_freeze(path: str | Path) -> None:
    Path(path).write_text(_run([sys.executable, "-m", "pip", "freeze"]) + "\n", encoding="utf-8")
