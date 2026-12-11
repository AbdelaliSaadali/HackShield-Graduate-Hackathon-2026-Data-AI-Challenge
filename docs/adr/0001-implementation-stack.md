# ADR-0001: M1 implementation stack

Status: accepted (M1), 2026-12-09

## Decision
- Python 3.13 (meets "3.12+"; the system default 3.10 does not). Lightweight `.venv` (~101 MB).
- Runtime deps limited to M1 needs: pydantic, jsonschema, rank-bm25, pypdf, PyYAML, defusedxml.
  No PyTorch/Transformers/OCR/CV, no model downloads. `api`/`vision`/`ocr` extras are declared but not installed.
- Offline first: M1 runs without Docker, DB or API keys. Persistence (Postgres), HTTP API and AI
  extractors stay in the architecture and come in later milestones (B-11..B-14).
- Isolation without containers: extractors and the arbiter run as `python -I` child processes with a
  scrubbed env, `cwd=/`, RLIMIT_CPU / RLIMIT_FSIZE=0 / no core dumps, a deadline kill and a
  `sys.addaudithook` capability denial (no network, no process spawn, no writes, reads only of
  interpreter/app code). This is defence in depth, **not** an OS sandbox; containers/seccomp are the
  production target (see known-limitations).
- pypdf instead of PyMuPDF (AGPL).

## Consequences
Fast, reproducible setup (`make setup` ≈ 21 s). Model-based extractors plug into
`extractors/registry.py` behind the same proposal/gateway contract.
