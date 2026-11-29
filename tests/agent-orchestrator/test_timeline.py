"""Active time: waits for the person never count."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import ao_helpers  # noqa: F401
from agent_orchestrator_lib import timeline
from agent_orchestrator_lib.metrics.model import Event


def at(day, hh, mm=0):
    return datetime(2026, 11, day, hh, mm, tzinfo=timezone.utc)


def test_overnight_wait_not_counted():
    events = [Event(ts=at(1, 10), kind="human"), Event(ts=at(1, 10, 5), kind="agent"),
              Event(ts=at(1, 10, 20), kind="agent"), Event(ts=at(2, 9), kind="human")]
    turns = timeline.turns(events)
    assert turns == [(at(1, 10), at(1, 10, 20))]
    assert timeline.seconds(turns) == 20 * 60


def test_second_turn_counts_separately():
    events = [Event(ts=at(1, 10), kind="human"), Event(ts=at(1, 10, 10), kind="agent"),
              Event(ts=at(1, 12), kind="human"), Event(ts=at(1, 12, 5), kind="agent")]
    assert timeline.seconds(timeline.turns(events)) == 15 * 60


def test_worker_turn_starts_at_run_start():
    events = [Event(ts=at(1, 10, 10), kind="agent")]
    assert timeline.turns(events, start=at(1, 10)) == [(at(1, 10), at(1, 10, 10))]


def test_parallel_union():
    a = [(at(1, 10), at(1, 10, 10))]
    b = [(at(1, 10, 5), at(1, 10, 15))]
    assert timeline.seconds(timeline.union(a + b)) == 15 * 60
    assert timeline.seconds(a) + timeline.seconds(b) == 20 * 60


def test_window_clips_orchestrator():
    turns = [(at(1, 9), at(1, 11))]
    clipped = timeline.clip(turns, (at(1, 10), at(1, 10, 30)))
    assert clipped == [(at(1, 10), at(1, 10, 30))]
    assert timeline.clip(turns, (at(2, 0), None)) == []
