"""The Orchestrator's own working window for an issue."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import paths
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
    _write(_file(repo, issue), data)
    return data


def finish(repo: Path, issue: int) -> dict:
    data = read(repo, issue)
    if not data:
        raise BlockedError("no_window", "issue-window start was never run for issue %d." % issue)
    data["finished_at"] = now_iso()
    _write(_file(repo, issue), data)
    return data
