"""Codex: ~/.codex/sessions/**/rollout-<ts>-<session>.jsonl.

token_count.info.total_token_usage is cumulative, so each event carries the
difference against the previous total. input is the non-cached part
(input_tokens - cached_input_tokens); output includes reasoning tokens, which
are also reported separately in `reasoning`: output ALREADY includes
reasoning, so never add the two (REASONING_IN_OUTPUT is True).
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from .model import (Event, Usage, as_int, find_one, parse_iso, read_jsonl,
                    safe_id)

_CONTEXT_PREFIXES = ("# AGENTS.md", "<environment_context", "<user_instructions",
                     "<permissions", "<turn_aborted")


def _is_human(payload: dict) -> bool:
    """A user message that is not the context Codex injects before the prompt."""
    parts = payload.get("content")
    if not isinstance(parts, list):
        return False
    texts = [p.get("text") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)]
    if not texts:
        return False
    return not any(t.lstrip().startswith(_CONTEXT_PREFIXES) for t in texts)


def _num(usage: dict, key: str) -> int:
    return as_int(usage.get(key)) or 0


def read(session_id: str, home: Path, extra: Optional[dict] = None) -> Optional[List[Event]]:
    if not safe_id(session_id):
        return None
    path = find_one(Path(home) / ".codex" / "sessions", "**/rollout-*-%s.jsonl" % session_id)
    if path is None:
        return None
    events: List[Event] = []
    model: Optional[str] = None
    prev = {"input": 0, "cached": 0, "write": 0, "output": 0, "reasoning": 0}
    for obj in read_jsonl(path):
        ts = parse_iso(obj.get("timestamp"))
        payload = obj.get("payload")
        if ts is None or not isinstance(payload, dict):
            continue
        kind = obj.get("type")
        if kind == "turn_context":
            if isinstance(payload.get("model"), str):
                model = payload["model"]
        elif kind == "response_item":
            if payload.get("type") == "message" and payload.get("role") == "user" and _is_human(payload):
                events.append(Event(ts=ts, kind="human"))
        elif kind == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info")
            total = info.get("total_token_usage") if isinstance(info, dict) else None
            if not isinstance(total, dict):
                continue
            cur = {
                "input": _num(total, "input_tokens"),
                "cached": _num(total, "cached_input_tokens"),
                "write": _num(total, "cache_write_input_tokens"),
                "output": _num(total, "output_tokens"),
                "reasoning": _num(total, "reasoning_output_tokens"),
            }
            delta = {k: max(cur[k] - prev[k], 0) for k in cur}
            prev = cur
            if not any(delta.values()):
                continue  # repeated token_count with the same totals
            events.append(Event(
                ts=ts, kind="agent", model=model,
                usage=Usage(input=max(delta["input"] - delta["cached"], 0),
                            output=delta["output"], cache_read=delta["cached"],
                            cache_write=delta["write"], reasoning=delta["reasoning"],
                            cost_usd=None)))
    return events
