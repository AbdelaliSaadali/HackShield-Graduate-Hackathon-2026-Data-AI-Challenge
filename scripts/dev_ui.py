"""Start the local VeriClaim API, worker, and browser app as one process group."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    npm = shutil.which("npm")
    if not npm or not (ROOT / "frontend/node_modules/.bin/vite").is_file():
        print("Install the frontend dependencies with make frontend-setup.", file=sys.stderr)
        return 1

    api_port = int(os.environ.get("VERICLAIM_API_PORT", "8000"))
    ui_port = int(os.environ.get("VERICLAIM_UI_PORT", "5173"))
    env = {**os.environ, "VERICLAIM_API_URL": f"http://127.0.0.1:{api_port}", "PYTHONDONTWRITEBYTECODE": "1"}
    commands = (
        ([sys.executable, "-m", "uvicorn", "app.api.main:app",
          "--host", "127.0.0.1", "--port", str(api_port)], ROOT),
        ([sys.executable, "-m", "app.worker"], ROOT),
        ([npm, "run", "dev", "--", "--port", str(ui_port), "--strictPort"], ROOT / "frontend"),
    )
    children: list[subprocess.Popen] = []

    def stop(*_args) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    print(f"VeriClaim workbench: http://127.0.0.1:{ui_port}", flush=True)
    try:
        for command, cwd in commands:
            children.append(subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True))
        while (finished := next((child for child in children if child.poll() is not None), None)) is None:
            time.sleep(0.25)
        print("A development service exited. Stopping the workbench.", file=sys.stderr)
        return finished.returncode or 1
    except KeyboardInterrupt:
        return 0
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for child in children:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    continue
        for child in children:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
