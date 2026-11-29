"""Claude Code: ~/.claude/projects/*/<session>.jsonl.

Reasoning: thinking tokens are already inside output_tokens and `reasoning` is
None, so output is complete (REASONING_IN_OUTPUT is True).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .model import (Event, Usage, as_int, find_one, parse_iso, read_jsonl,
                    safe_id)


def _is_human(message: dict) -> bool:
    content = message.get("content")
    if isinstance(content, str):
        return bool(content.strip())
    if isinstance(content, list):
        kinds = [part.get("type") for part in content if isinstance(part, dict)]
        if "tool_result" in kinds:
            return False
        return "text" in kinds
    return False


def read(session_id: str, home: Path, extra: Optional[dict] = None) -> Optional[List[Event]]:
    if not safe_id(session_id):
        return None
    path = find_one(Path(home) / ".claude" / "projects", "*/%s.jsonl" % session_id)
    if path is None:
        return None
    return _parse(path)


def _parse(path: Path) -> List[Event]:
    events: List[Event] = []
    seen_ids = set()
    for obj in read_jsonl(path):
        kind = obj.get("type")
        message = obj.get("message")
        ts = parse_iso(obj.get("timestamp"))
        if ts is None or not isinstance(message, dict):
            continue
        if kind == "user":
            if _is_human(message):
                events.append(Event(ts=ts, kind="human"))
        elif kind == "assistant":
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            mid = message.get("id")
            if mid:
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)
            creation = usage.get("cache_creation")
            write_1h = (as_int(creation.get("ephemeral_1h_input_tokens"))
                        if isinstance(creation, dict) else None)
            events.append(Event(
                ts=ts, kind="agent", model=message.get("model"),
                usage=Usage(
                    input=as_int(usage.get("input_tokens")),
                    output=as_int(usage.get("output_tokens")),
                    cache_read=as_int(usage.get("cache_read_input_tokens")),
                    cache_write=as_int(usage.get("cache_creation_input_tokens")),
                    reasoning=None, cost_usd=None, cache_write_1h=write_1h)))
    return events


@dataclass
class SubagentLog:
    """A subagent the Orchestrator launched inside its own session."""
    agent_id: str
    description: str
    model: Optional[str]
    events: List[Event] = field(default_factory=list)


def read_subagents(session_id: str, home: Path) -> List[SubagentLog]:
    """Subagents of a session: ~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl
    (same line format as a transcript) plus agent-<id>.meta.json (description, model, ...).
    Returns [] when there are none or the session id is unsafe."""
    if not safe_id(session_id):
        return []
    root = Path(home) / ".claude" / "projects"
    if not root.is_dir():
        return []
    found: List[SubagentLog] = []
    for path in sorted(root.glob("*/%s/subagents/agent-*.jsonl" % session_id)):
        if not path.is_file():
            continue
        agent_id = path.stem[len("agent-"):]
        meta: dict = {}
        try:
            loaded = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, ValueError):
            pass
        description = meta.get("description")
        model = meta.get("model")
        found.append(SubagentLog(
            agent_id=agent_id,
            description=description if isinstance(description, str) else "",
            model=model if isinstance(model, str) else None,
            events=_parse(path)))
    return found
