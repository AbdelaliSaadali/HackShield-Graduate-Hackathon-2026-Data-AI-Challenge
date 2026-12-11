"""Capability denial for untrusted or pure code running in a child process.

`deny_capabilities()` installs a Python audit hook that refuses file opens, network, process
creation and a few other escape hatches. It is installed AFTER all imports are done, so the
child can still load code, but cannot touch the filesystem or network while it handles data.
Audit hooks cannot be removed once installed, which is why this only runs in child processes.

This is defence in depth on top of OS limits (RLIMIT_CPU, RLIMIT_FSIZE=0, scrubbed env).
It is not a container sandbox; see docs/known-limitations.md.
"""

from __future__ import annotations

import sys

_BLOCKED_PREFIXES = (
    "socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork",
    "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.symlink", "os.link",
    "shutil.", "urllib.", "http.", "ctypes.", "webbrowser.", "pty.", "import",
)


class CapabilityDenied(RuntimeError):
    pass


def _code_roots() -> tuple[str, ...]:
    import os

    app_dir = os.path.dirname(os.path.abspath(__file__))
    return tuple({os.path.realpath(r) + os.sep for r in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
                 | {app_dir + os.sep})


def deny_capabilities(allow_imports: bool = False) -> None:
    """Deny I/O. With allow_imports, read-only opens of interpreter/library code remain possible."""
    roots = _code_roots()

    def hook(event: str, args: tuple) -> None:
        if event == "open":
            path, mode = args[0], args[1]
            readonly = mode is None or (isinstance(mode, str) and not set(mode) & set("wax+"))
            if (allow_imports and readonly and isinstance(path, str)
                    and path.startswith(roots) and ".." not in path):
                return
            raise CapabilityDenied("file access denied in sandboxed stage")
        if event == "import" and allow_imports:
            return
        if event.startswith(_BLOCKED_PREFIXES):
            raise CapabilityDenied(f"capability denied: {event}")

    sys.addaudithook(hook)


def apply_rlimits(cpu_seconds: int) -> None:
    """Called in the child before exec (preexec_fn). POSIX only."""
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # the child may not write files
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass
