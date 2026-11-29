"""Active working time: intervals from events; waits for the person never count."""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Sequence, Tuple

from .metrics.model import Event

Interval = Tuple[datetime, datetime]


def turns(events: Sequence[Event], start: Optional[datetime] = None) -> List[Interval]:
    """A turn runs from a human event (or `start` for a worker) to the last agent
    event before the next human event."""
    result: List[Interval] = []
    begin = start
    last: Optional[datetime] = None

    def close() -> None:
        if begin is not None and last is not None and last >= begin:
            result.append((begin, last))

    for event in sorted(events, key=lambda e: e.ts):
        if event.kind == "human":
            close()
            begin, last = event.ts, None
        else:
            if begin is None:
                begin = event.ts
            last = event.ts
    close()
    return result


def clip(intervals: Sequence[Interval], window: Tuple[Optional[datetime], Optional[datetime]]) -> List[Interval]:
    lo, hi = window
    result: List[Interval] = []
    for a, b in intervals:
        if lo is not None and a < lo:
            a = lo
        if hi is not None and b > hi:
            b = hi
        if b > a:
            result.append((a, b))
    return result


def union(intervals: Sequence[Interval]) -> List[Interval]:
    merged: List[Interval] = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            if b > merged[-1][1]:
                merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def seconds(intervals: Sequence[Interval]) -> float:
    return sum((b - a).total_seconds() for a, b in intervals)
