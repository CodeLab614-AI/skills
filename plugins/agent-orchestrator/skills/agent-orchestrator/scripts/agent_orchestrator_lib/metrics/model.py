"""Common shape of what the readers return, plus small parsing helpers."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterator, Literal, Optional


# Whether `output` already contains the reasoning/thinking tokens (True: do not
# add `reasoning` to `output` when pricing; False: they are disjoint counts;
# None: not verified, the caller must not assume either).
REASONING_IN_OUTPUT: Dict[str, Optional[bool]] = {
    "claude": True,       # thinking is inside output_tokens; reasoning is None
    "codex": True,        # output_tokens includes reasoning_output_tokens
    "pi": True,           # output includes reasoning
    "opencode": False,    # output and reasoning are separate counts
    "antigravity": None,  # not verified: total = input + output, thinking may be a subset of output or disjoint
}


@dataclass(frozen=True)
class Usage:
    """Token counts and cost; None means the tool did not report that value."""
    input: Optional[int] = None
    output: Optional[int] = None
    cache_read: Optional[int] = None
    cache_write: Optional[int] = None
    reasoning: Optional[int] = None
    cost_usd: Optional[float] = None
    cache_write_1h: Optional[int] = None  # part of cache_write kept 1 hour (cache_write is the total)


@dataclass(frozen=True)
class Event:
    ts: datetime
    kind: Literal["human", "agent"]
    model: Optional[str] = None
    usage: Optional[Usage] = None


def parse_iso(value: object) -> Optional[datetime]:
    """ISO-8601 (with Z or offset) to an aware datetime; None if unusable."""
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def from_epoch_ms(value: object) -> Optional[datetime]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def as_int(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def as_float(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def read_jsonl(path: Path) -> Iterator[dict]:
    """Yield each JSON object line; broken lines are skipped."""
    with open(str(path), "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                yield obj


def safe_id(session_id: object) -> bool:
    """A session id used in a file pattern must not carry path or glob characters."""
    if not isinstance(session_id, str) or not session_id:
        return False
    return not any(ch in session_id for ch in "/\\*?[]") and session_id not in (".", "..")


def find_one(root: Path, pattern: str) -> Optional[Path]:
    """Newest file under root matching the glob pattern, or None."""
    if not root.is_dir():
        return None
    files = [p for p in root.glob(pattern) if p.is_file()]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)
