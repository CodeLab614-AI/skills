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
            "kept": [str(p) for p in result.kept], "hook": result.hook,
            "hook_path": str(result.hook_path) if result.hook_path else None}


COMMANDS["check"] = (_configure_repo, _handle_check)
COMMANDS["init"] = (_configure_repo, _handle_init)


def _launch_args(parser):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, default=None)
    parser.add_argument("--role", required=True)
    parser.add_argument("--tool", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", default=None)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--prompt-file", required=True)


def _handle_launch(args) -> dict:
    from dataclasses import asdict

    from agent_orchestrator_lib import launcher
    spec = launcher.RunSpec(issue=args.issue, task=args.task, role=args.role, tool=args.tool,
                            model=args.model, effort=args.effort, cwd=Path(args.cwd),
                            prompt_file=Path(args.prompt_file))
    if not spec.prompt_file.is_file():
        raise BlockedError("bad_input", "Prompt file not found: %s" % args.prompt_file)
    launcher.build_argv(spec, spec.prompt_file, "x", Path("x"))  # unknown tool refused before a slot is taken
    record = launcher.launch(spec)
    return {"ok": True, "run_id": record.run_id, "pid": record.pid, "output_path": record.output_path,
            "record": asdict(record)}


def _runs_args(parser):
    _configure_repo(parser)
    parser.add_argument("--issue", type=int, default=None)


def _handle_runs(args) -> dict:
    from dataclasses import asdict

    from agent_orchestrator_lib import runs
    return {"ok": True, "runs": [asdict(r) for r in runs.list_runs(Path(args.repo), args.issue)]}


def _wait_args(parser):
    parser.add_argument("--run-id", required=True)
    _configure_repo(parser)


def _handle_wait_run(args) -> dict:
    from agent_orchestrator_lib import launcher
    record = launcher.wait_run(Path(args.repo), args.run_id)
    return {"ok": True, "run_id": record.run_id, "exit_code": record.exit_code}


COMMANDS["launch"] = (_launch_args, _handle_launch)
COMMANDS["runs"] = (_runs_args, _handle_runs)
COMMANDS["_wait-run"] = (_wait_args, _handle_wait_run)  # internal: the detached waiter


def _window_args(parser):
    parser.add_argument("action", choices=["start", "finish", "done"])
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, default=None)
    parser.add_argument("--subissue", type=int, default=None)
    parser.add_argument("--tool", default=None)
    parser.add_argument("--session-id", default=None)
    _configure_repo(parser)


def _handle_window(args) -> dict:
    from agent_orchestrator_lib import issue_window
    repo = Path(args.repo)
    if args.action == "done":
        if args.task is None or args.subissue is None:
            raise BlockedError("bad_input", "issue-window done needs --task and --subissue.")
        return {"ok": True, "window": issue_window.done(repo, args.issue, args.task, args.subissue)}
    if args.action == "start":
        return {"ok": True, "window": issue_window.start(repo, args.issue, args.tool, args.session_id)}
    return {"ok": True, "window": issue_window.finish(repo, args.issue)}


def _metrics_args(parser):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--post", action="store_true")
    parser.add_argument("--prices", default=None)
    _configure_repo(parser)


def _handle_metrics(args) -> dict:
    from agent_orchestrator_lib import live_metrics, paths, prices, report
    if not args.out and not args.post:
        raise BlockedError("bad_input", "metrics needs --out <file> and/or --post.")
    table = prices.load(Path(args.prices) if args.prices else paths.skill_root() / "scripts" / "prices.json")
    rows, totals = report.build(Path(args.repo), args.issue, Path.home(), table)
    text = report.render(args.issue, rows, totals)
    result = {"ok": True, "rows": len(rows)}
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        result["out"] = str(out)
    if args.post:
        result["posted"] = live_metrics.post(Path(args.repo), args.issue, text)
    return result


COMMANDS["issue-window"] = (_window_args, _handle_window)
COMMANDS["metrics"] = (_metrics_args, _handle_metrics)


def _session_start_args(parser):
    parser.add_argument("--tool", default="")
    parser.add_argument("--session-id", default=None)


def _handle_session_start(args) -> dict:
    """Hook entry: prints the tool's own JSON (not the CLI envelope); never fails the session."""
    try:
        from agent_orchestrator_lib import session_start, sessions

        tool = args.tool
        if tool not in session_start.TOOLS:
            raise BlockedError("unknown_tool", "Unknown tool: %s" % tool)
        env = dict(os.environ)
        payload: dict = {}
        if env.get("AGENT_ORCHESTRATOR_ROLE") != "worker" and tool in ("claude", "codex", "antigravity"):
            data = json.loads(sys.stdin.read())
            if not isinstance(data, dict):
                raise ValueError("the hook payload is not a JSON object")
            payload = data
        cwd = Path(payload["cwd"]) if isinstance(payload.get("cwd"), str) and payload["cwd"] else Path.cwd()
        text = session_start.render(tool, payload, env, cwd)
        if text:
            try:
                sessions.record_start(tool, session_start.session_id_of(tool, payload, args.session_id), cwd)
            except Exception as exc:  # noqa: BLE001 - the chat still starts as the Orchestrator
                errors.log_error("session-start", exc)
            sys.stdout.write(text + "\n")
    except BaseException as exc:  # noqa: BLE001 - a hook must never break the session
        errors.log_error("session-start", exc)
    raise SystemExit(0)


COMMANDS["session-start"] = (_session_start_args, _handle_session_start)


def _guard_args(parser):
    parser.add_argument("--tool", default="")


def _handle_guard(args) -> dict:
    """Hook entry: prints the tool's deny output (nothing when allowed); never fails the command."""
    try:
        from agent_orchestrator_lib import guard

        data = json.loads(sys.stdin.read())
        found = guard.payload_command(args.tool, data, Path.cwd())
        if found is not None:
            text = guard.render(args.tool, guard.check_command(found[0], found[1]))
            if text:
                sys.stdout.write(text + "\n")
    except BaseException as exc:  # noqa: BLE001 - a guard must never break the session
        errors.log_error("guard", exc)
    raise SystemExit(0)


COMMANDS["guard"] = (_guard_args, _handle_guard)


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
