"""The only place that starts child processes: argv lists, never a shell."""
from __future__ import annotations

import subprocess  # nosec B404
from pathlib import Path
from typing import Callable, List, Mapping, Optional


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


def _open_in(path: Optional[Path]):
    return subprocess.DEVNULL if path is None else open(str(path), "rb")


def run_to_file(argv: List[str], cwd: Path, env: Optional[Mapping[str, str]],
                stdout_path: Path, stdin_path: Optional[Path] = None,
                on_start: Optional[Callable[[int], None]] = None) -> int:
    """Run argv to completion, stdout+stderr appended to stdout_path.

    Returns the exit code; a negative value means killed by that signal, 127 a
    missing executable.
    """
    stdin = _open_in(stdin_path)
    try:
        with open(str(stdout_path), "ab") as out:
            try:
                child = subprocess.Popen(  # nosec B603
                    argv, cwd=str(cwd), env=None if env is None else dict(env),
                    stdin=stdin, stdout=out, stderr=subprocess.STDOUT)
            except OSError as exc:
                out.write(("cannot start %s: %s\n" % (argv[0] if argv else "?", exc)).encode("utf-8"))
                return 127
            if on_start is not None:
                on_start(child.pid)
            return child.wait()
    finally:
        if stdin is not subprocess.DEVNULL:
            stdin.close()


def spawn_detached(argv: List[str], cwd: Path, env: Optional[Mapping[str, str]],
                   stdout_path: Path, stdin_path: Optional[Path] = None) -> int:
    """Start argv in its own session and return its pid without waiting."""
    stdin = _open_in(stdin_path)
    try:
        with open(str(stdout_path), "ab") as out:
            child = subprocess.Popen(  # nosec B603
                argv, cwd=str(cwd), env=None if env is None else dict(env),
                stdin=stdin, stdout=out, stderr=subprocess.STDOUT,
                start_new_session=True, close_fds=True)
            return child.pid
    finally:
        if stdin is not subprocess.DEVNULL:
            stdin.close()
