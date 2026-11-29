"""Antigravity: only a worker's saved launcher output is read in phase 1.

The Orchestrator's own conversation DB is protobuf and is not read: without
extra["output_path"] the reader returns None.

Reasoning: not verified. total_tokens excludes thinking; thinking may be a
subset of output or disjoint from it (REASONING_IN_OUTPUT is None).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from .model import Event, Usage, as_int


def read(session_id: str, home: Path, extra: Optional[dict] = None) -> Optional[List[Event]]:
    output_path = (extra or {}).get("output_path")
    if not output_path:
        return None
    path = Path(output_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        mtime = path.stat().st_mtime
    except (OSError, ValueError):
        return None
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return None
    return [Event(
        ts=datetime.fromtimestamp(mtime, tz=timezone.utc), kind="agent",
        model=(extra or {}).get("model"),
        usage=Usage(input=as_int(usage.get("input_tokens")),
                    output=as_int(usage.get("output_tokens")),
                    cache_read=as_int(usage.get("cache_read_tokens")),
                    cache_write=None,
                    reasoning=as_int(usage.get("thinking_tokens")),
                    cost_usd=None))]
