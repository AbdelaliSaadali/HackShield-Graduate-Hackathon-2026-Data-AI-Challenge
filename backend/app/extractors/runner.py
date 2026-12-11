"""Bounded execution of extractors in isolated child processes.

Pattern adapted (idea, rewritten) from Ed_and_eddy `pipeline/extract.py`: one interpreter per job,
scrubbed environment, killed at the deadline. Added here: `-I` isolated mode, RLIMIT_CPU and
RLIMIT_FSIZE=0, an in-child audit hook, and a generation token so a late result can never be
promoted (the gateway checks it).
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
from dataclasses import dataclass

from pydantic import ValidationError

from ..domain.errors import ErrorCode, StageError
from ..domain.proposals import EvidenceProposal
from .base import ExtractionContext
from .registry import EXTRACTORS


@dataclass(frozen=True)
class RunOutcome:
    proposal: EvidenceProposal | None
    error: StageError | None
    duration_ms: float
    attempts: int


def _child_env() -> dict[str, str]:
    # No secrets, no PYTHONPATH tricks, no proxies: only what the interpreter needs.
    return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}


def _preexec(cpu_seconds: int):
    def fn() -> None:
        from ..sandbox import apply_rlimits

        apply_rlimits(cpu_seconds)

    return fn


def run_isolated(name: str, ctx: ExtractionContext, deadline_s: float = 30.0, retries: int = 1,
                 options: dict | None = None) -> RunOutcome:
    """Run extractor `name` on `ctx` in a child process. Only transient failures are retried.
    `options` (feature flags, resolved by the parent: extractors/options.py) are passed in the job,
    because the child's environment is scrubbed."""
    job = json.dumps({
        "extractor": name,
        "options": options or {},
        "context": ctx.model_dump(mode="json", exclude={"content"}),
        "content_b64": base64.b64encode(ctx.content).decode("ascii"),
    }).encode("utf-8")
    start = time.perf_counter()
    attempts = 0
    error: StageError | None = None
    while attempts <= retries:
        attempts += 1
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-m", "app.extractors.worker"],
                input=job, capture_output=True, timeout=deadline_s, env=_child_env(),
                preexec_fn=_preexec(max(1, int(deadline_s) + 1)), cwd="/", check=False,
            )
        except subprocess.TimeoutExpired:
            # subprocess.run kills the child on timeout: nothing it computes can come back.
            error = StageError(stage=name, code=ErrorCode.JOB_TIMEOUT, retryable=True,
                               message=f"extractor exceeded its {deadline_s:.0f}s deadline",
                               artifact_id=ctx.artifact.artifact_id)
            continue
        if proc.returncode != 0:
            return RunOutcome(None, StageError(stage=name, code=ErrorCode.EXTRACTION_FAILED,
                                               message=f"extractor process exited with code {proc.returncode}",
                                               artifact_id=ctx.artifact.artifact_id),
                              _ms(start), attempts)
        try:
            proposal = EvidenceProposal.model_validate_json(proc.stdout)
        except ValidationError:
            return RunOutcome(None, StageError(stage=name, code=ErrorCode.EXTRACTION_FAILED,
                                               message="extractor output failed schema validation",
                                               artifact_id=ctx.artifact.artifact_id), _ms(start), attempts)
        return RunOutcome(proposal, None, _ms(start), attempts)
    return RunOutcome(None, error, _ms(start), attempts)


def build_extractor(name: str, options: dict | None = None):
    """Instantiate an extractor with its options and run its optional `prepare()` (model loading, which
    reads files: in a child it happens BEFORE the capability lockdown)."""
    extractor = EXTRACTORS[name](**(options or {}))
    prepare = getattr(extractor, "prepare", None)
    if prepare is not None:
        prepare()
    return extractor


def run_inprocess(name: str, ctx: ExtractionContext, options: dict | None = None) -> RunOutcome:
    """Same contract without isolation; used only by unit tests and `--no-isolation` debugging."""
    start = time.perf_counter()
    try:
        return RunOutcome(build_extractor(name, options).extract(ctx), None, _ms(start), 1)
    except Exception as exc:  # noqa: BLE001
        return RunOutcome(None, StageError(stage=name, code=ErrorCode.EXTRACTION_FAILED,
                                           message=type(exc).__name__, artifact_id=ctx.artifact.artifact_id),
                          _ms(start), 1)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


__all__ = ["RunOutcome", "build_extractor", "run_isolated", "run_inprocess"]
