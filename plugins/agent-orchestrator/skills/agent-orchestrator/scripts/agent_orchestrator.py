#!/usr/bin/env python3
"""agent-orchestrator CLI: argparse and subcommand dispatch only."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent_orchestrator_lib import errors  # noqa: E402
from agent_orchestrator_lib.errors import BlockedError  # noqa: E402

# name -> (configure(subparser), handler(args) -> dict). Later tasks add entries.
COMMANDS: dict = {}


def _task_args(parser, with_message=False):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, required=True)
    parser.add_argument("--branch", required=True)
    if with_message:
        parser.add_argument("--message", required=True)


def _task_start(args):
    from agent_orchestrator_lib import worktrees
    path = worktrees.task_start(Path.cwd(), args.branch, args.issue, args.task)
    return {"ok": True, "worktree": str(path), "branch": "agent/%d-%d" % (args.issue, args.task)}


def _task_merge(args):
    from agent_orchestrator_lib import worktrees
    sha = worktrees.task_merge(Path.cwd(), args.branch, args.issue, args.task, args.message)
    return {"ok": True, "merge_commit": sha}


COMMANDS["task-start"] = (_task_args, _task_start)
COMMANDS["task-merge"] = (lambda p: _task_args(p, True), _task_merge)


def _configure_repo(sub) -> None:
    sub.add_argument("--repo", default=".")


def _handle_check(args) -> dict:
    from agent_orchestrator_lib import checks

    return checks.run_check(Path(args.repo))


def _handle_init(args) -> dict:
    from agent_orchestrator_lib import init_project

    result = init_project.init(Path(args.repo))
    return {"ok": True, "created": [str(p) for p in result.created],
            "kept": [str(p) for p in result.kept]}


COMMANDS["check"] = (_configure_repo, _handle_check)
COMMANDS["init"] = (_configure_repo, _handle_init)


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
        raise BlockedError("bad_input", message)


def build_parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(prog="agent_orchestrator")
    sub = parser.add_subparsers(dest="command")
    for name, (configure, _handler) in COMMANDS.items():
        configure(sub.add_parser(name))
    return parser


def main(argv=None) -> int:
    _setup_io()
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if not args or args[0].startswith("-") and args[0] not in ("-h", "--help"):
            raise BlockedError("bad_input", "A subcommand is required.")
        if args[0] not in COMMANDS and args[0] not in ("-h", "--help"):
            raise BlockedError("unknown_command", "Unknown command: %s" % args[0])
        parsed = build_parser().parse_args(args)
        return _emit(COMMANDS[parsed.command][1](parsed))
    except BlockedError as exc:
        return _emit({"ok": False, "error": {"code": exc.code, "message": exc.message}}, 2)
    except Exception as exc:  # noqa: BLE001 - last line of defence, reported as JSON
        errors.log_error("main", exc)
        return _emit({"ok": False, "error": {"code": "internal_error", "message": str(exc)}}, 1)


if __name__ == "__main__":
    sys.exit(main())
