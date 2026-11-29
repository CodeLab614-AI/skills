"""The only place that starts child processes: argv lists, never a shell."""
from __future__ import annotations

import subprocess  # nosec B404
from pathlib import Path
from typing import List, Mapping, Optional


def run(argv: List[str], cwd: Path, env: Optional[Mapping[str, str]] = None,
        timeout: float = 30) -> "subprocess.CompletedProcess":
    """Run argv in cwd and capture text output. A non-zero exit does not raise.

    `env`, when given, is the complete environment of the child. A timeout or a
    missing executable is reported as returncode -1 / 127 with the reason in stderr.
    """
    try:
        # argv list, no shell; enforced by tests/security/guardrails.py
        return subprocess.run(  # nosec B603
            argv, cwd=str(cwd), env=None if env is None else dict(env),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(argv, -1, _text(exc.stdout), "timeout")
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def _text(value) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value
