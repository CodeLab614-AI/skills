"""OpenCode: ~/.local/share/opencode/opencode.db, table session_message (read-only).

Reasoning: `output` and `reasoning` are disjoint counts, so a total is
output + reasoning (REASONING_IN_OUTPUT is False).
An assistant event is stamped with time.completed (else time.created) so the
last step of a turn keeps its duration; a user event uses time.created.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import List, Optional

from .model import Event, Usage, as_float, as_int, from_epoch_ms, safe_id


def _ts(data: dict, kind: str):
    time = data.get("time")
    if not isinstance(time, dict):
        return None
    if kind == "assistant":
        return from_epoch_ms(time.get("completed")) or from_epoch_ms(time.get("created"))
    return from_epoch_ms(time.get("created"))


def read(session_id: str, home: Path, extra: Optional[dict] = None) -> Optional[List[Event]]:
    if not safe_id(session_id):
        return None
    db = Path(home) / ".local" / "share" / "opencode" / "opencode.db"
    if not db.is_file():
        return None
    uri = "file:%s?mode=ro" % str(db).replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error:
        return None
    try:
        rows = conn.execute(
            "SELECT type, data FROM session_message WHERE session_id = ? "
            "AND type IN ('assistant', 'user') ORDER BY seq", (session_id,)).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if not rows:
        return None
    events: List[Event] = []
    for kind, raw in rows:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        ts = _ts(data, kind)
        if ts is None:
            continue
        if kind == "user":
            events.append(Event(ts=ts, kind="human"))
            continue
        tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
        cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
        model = data.get("model")
        events.append(Event(
            ts=ts, kind="agent",
            model=model.get("id") if isinstance(model, dict) else None,
            usage=Usage(input=as_int(tokens.get("input")), output=as_int(tokens.get("output")),
                        cache_read=as_int(cache.get("read")), cache_write=as_int(cache.get("write")),
                        reasoning=as_int(tokens.get("reasoning")),
                        cost_usd=as_float(data.get("cost")))))
    return events
