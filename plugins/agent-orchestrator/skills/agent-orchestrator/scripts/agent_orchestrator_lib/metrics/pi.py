"""pi: ~/.pi/agent/sessions/**/<ts>_<session>.jsonl.

Reasoning: `output` ALREADY includes reasoning; `reasoning` is informational,
never add it to output (REASONING_IN_OUTPUT is True).
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .model import (Event, Usage, as_float, as_int, find_one, parse_iso,
                    read_jsonl, safe_id)


def read(session_id: str, home: Path, extra: Optional[dict] = None) -> Optional[List[Event]]:
    if not safe_id(session_id):
        return None
    path = find_one(Path(home) / ".pi" / "agent" / "sessions", "**/*_%s.jsonl" % session_id)
    if path is None:
        return None
    events: List[Event] = []
    for obj in read_jsonl(path):
        message = obj.get("message")
        ts = parse_iso(obj.get("timestamp"))
        if obj.get("type") != "message" or ts is None or not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "user":
            events.append(Event(ts=ts, kind="human"))
        elif role == "assistant" and isinstance(message.get("usage"), dict):
            usage = message["usage"]
            cost = usage.get("cost")
            events.append(Event(
                ts=ts, kind="agent", model=message.get("model"),
                usage=Usage(input=as_int(usage.get("input")), output=as_int(usage.get("output")),
                            cache_read=as_int(usage.get("cacheRead")),
                            cache_write=as_int(usage.get("cacheWrite")),
                            reasoning=as_int(usage.get("reasoning")),
                            cost_usd=as_float(cost.get("total")) if isinstance(cost, dict) else None)))
    return events
