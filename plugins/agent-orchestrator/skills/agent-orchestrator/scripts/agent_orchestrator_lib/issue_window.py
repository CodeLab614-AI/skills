"""The Orchestrator's own working window for an issue."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import cli_registry, paths
from .errors import BlockedError
from .runs import now_iso


def _file(repo: Path, issue: int) -> Path:
    return paths.repo_state(repo) / "issues" / ("%d.json" % issue)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%d.tmp" % (path.stem, os.getpid()))
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(path))


def read(repo: Path, issue: int) -> Optional[dict]:
    try:
        data = json.loads(_file(repo, issue).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def data_prev_done(prev: Optional[dict]) -> bool:
    return bool(prev and isinstance(prev.get("done"), list) and prev["done"])


def start(repo: Path, issue: int, tool: Optional[str], session_id: Optional[str]) -> dict:
    """Open the window. An open window keeps its start time (tool/session may be updated)."""
    data = read(repo, issue)
    if data and not data.get("finished_at"):
        if tool:
            data["tool"] = tool
        if session_id:
            data["session_id"] = session_id
    else:
        data = {"issue": issue, "tool": tool, "session_id": session_id,
                "started_at": now_iso(), "finished_at": None}
        if data_prev_done(read(repo, issue)):
            data["done"] = read(repo, issue)["done"]
    _write(_file(repo, issue), data)
    return data


def finish(repo: Path, issue: int) -> dict:
    data = read(repo, issue)
    if not data:
        raise BlockedError("no_window", "issue-window start was never run for issue %d." % issue)
    data["finished_at"] = now_iso()
    _write(_file(repo, issue), data)
    return data


def done(repo: Path, issue: int, task: int, subissue: int) -> dict:
    """Record that the sub-issue's task was merged (once per sub-issue)."""
    data = read(repo, issue)
    if not data:
        raise BlockedError("no_window", "issue-window start was never run for issue %d." % issue)
    items = [d for d in data.get("done", []) if isinstance(d, dict)]
    if not any(d.get("subissue") == subissue for d in items):
        items.append({"task": task, "subissue": subissue, "at": now_iso()})
    data["done"] = items
    _write(_file(repo, issue), data)
    return data


# ---- CLI subcommands ----

def _window_args(parser):
    parser.add_argument("action", choices=["start", "finish", "done"])
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, default=None)
    parser.add_argument("--subissue", type=int, default=None)
    parser.add_argument("--tool", default=None)
    parser.add_argument("--session-id", default=None)
    cli_registry.configure_repo(parser)


def _handle_window(args) -> dict:
    repo = Path(args.repo)
    if args.action == "done":
        if args.task is None or args.subissue is None:
            raise BlockedError("bad_input", "issue-window done needs --task and --subissue.")
        return {"ok": True, "window": done(repo, args.issue, args.task, args.subissue)}
    if args.action == "start":
        return {"ok": True, "window": start(repo, args.issue, args.tool, args.session_id)}
    return {"ok": True, "window": finish(repo, args.issue)}


def register(commands: dict) -> None:
    cli_registry.add(commands, "issue-window", _window_args, _handle_window)
