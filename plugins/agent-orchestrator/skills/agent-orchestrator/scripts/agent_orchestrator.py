#!/usr/bin/env python3
"""agent-orchestrator CLI: argparse and subcommand dispatch only."""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HOOK_COMMANDS = ("session-start", "guard")


def load_modules() -> tuple:
    """Explicit list of the modules that register subcommands (plain imports, in --help order)."""
    from agent_orchestrator_lib import (
        checks, guard, init_project, issue_window, launcher, report, runs, session_start, worktrees,
    )
    return (worktrees, checks, init_project, launcher, runs, issue_window, report, session_start, guard)


def load_commands() -> dict:
    """name -> (configure(subparser), handler(args) -> dict); each module registers its own."""
    commands: dict = {}
    for module in load_modules():
        module.register(commands)
    return commands


def _setup_io() -> None:
    """JSON is always UTF-8, whatever the locale."""
    for stream, errs in ((sys.stdout, "replace"), (sys.stdin, "strict")):
        try:
            stream.reconfigure(encoding="utf-8", errors=errs)
        except (AttributeError, ValueError, OSError):
            pass


def _emit(payload: dict, code: int = 0) -> int:
    try:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except (UnicodeError, ValueError):
        sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
    return code


class JsonArgumentParser(argparse.ArgumentParser):
    """Turn argparse usage errors into a refusal (exit 2, JSON)."""

    def error(self, message):
        from agent_orchestrator_lib.errors import BlockedError
        raise BlockedError("bad_input", message)


def build_parser(commands: dict) -> argparse.ArgumentParser:
    parser = JsonArgumentParser(prog="agent_orchestrator")
    sub = parser.add_subparsers(dest="command")
    for name, (configure, _handler) in commands.items():
        configure(sub.add_parser(name))
    return parser


def _run_hook(args: list) -> int:
    """session-start / guard: only their own module is imported; any failure is logged, exit 0."""
    try:
        commands: dict = {}
        if args[0] == "session-start":
            from agent_orchestrator_lib import session_start
            session_start.register(commands)
        else:
            from agent_orchestrator_lib import guard
            guard.register(commands)
        parsed = build_parser(commands).parse_args(args)
        commands[parsed.command][1](parsed)
    except BaseException as exc:  # noqa: BLE001 - a hook must never break the session
        if not isinstance(exc, SystemExit):
            try:
                from agent_orchestrator_lib import errors
                errors.log_error(args[0], exc)
            except BaseException:  # noqa: BLE001 - even the logger may be broken: stay silent
                pass
    return 0


def main(argv=None) -> int:
    _setup_io()
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in HOOK_COMMANDS:
        return _run_hook(args)
    try:
        from agent_orchestrator_lib import errors
        from agent_orchestrator_lib.errors import BlockedError
    except Exception as exc:  # noqa: BLE001
        return _emit({"ok": False, "error": {"code": "internal_error", "message": str(exc)}}, 1)
    try:
        if not args or args[0].startswith("-") and args[0] not in ("-h", "--help"):
            raise BlockedError("bad_input", "A subcommand is required.")
        commands = load_commands()
        if args[0] not in commands and args[0] not in ("-h", "--help"):
            raise BlockedError("unknown_command", "Unknown command: %s" % args[0])
        parsed = build_parser(commands).parse_args(args)
        return _emit(commands[parsed.command][1](parsed))
    except BlockedError as exc:
        return _emit({"ok": False, "error": {"code": exc.code, "message": exc.message}}, 2)
    except Exception as exc:  # noqa: BLE001 - last line of defence, reported as JSON
        errors.log_error("main", exc)
        return _emit({"ok": False, "error": {"code": "internal_error", "message": str(exc)}}, 1)


if __name__ == "__main__":
    sys.exit(main())
