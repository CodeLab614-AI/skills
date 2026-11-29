"""Slot limit: five live workers per repo; dead or old slots are freed."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from agent_orchestrator_lib import slots


def _dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_sixth_slot_refused(tmp_path):
    for n in range(5):
        assert slots.acquire(tmp_path, "run-%d" % n, os.getpid()) is True
    assert slots.acquire(tmp_path, "run-5", os.getpid()) is False
    assert sorted(slots.live(tmp_path)) == ["run-%d" % n for n in range(5)]


def test_release_frees_a_slot(tmp_path):
    for n in range(5):
        slots.acquire(tmp_path, "run-%d" % n, os.getpid())
    slots.release(tmp_path, "run-0")
    slots.release(tmp_path, "never-existed")
    assert slots.acquire(tmp_path, "run-9", os.getpid()) is True


def test_dead_pid_slot_freed(tmp_path):
    slots.acquire(tmp_path, "gone", _dead_pid())
    assert slots.live(tmp_path) == []
    for n in range(5):
        assert slots.acquire(tmp_path, "run-%d" % n, os.getpid()) is True


def test_old_slot_freed(tmp_path):
    slots.acquire(tmp_path, "old", os.getpid())
    path = tmp_path / "old.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["started"] = time.time() - 3 * 3600 - 60
    path.write_text(json.dumps(data), encoding="utf-8")
    assert slots.live(tmp_path) == []
    assert not path.exists()


def test_set_pid(tmp_path):
    slots.acquire(tmp_path, "a", os.getpid())
    slots.set_pid(tmp_path, "a", _dead_pid())
    assert slots.live(tmp_path) == []


def test_never_more_than_five_under_concurrency(tmp_path):
    import multiprocessing
    ctx = multiprocessing.get_context("fork")
    owner = os.getpid()

    def contender(barrier, directory, run_id, queue):
        barrier.wait()
        queue.put(slots.acquire(directory, run_id, owner, 5))

    for round_no in range(25):
        directory = tmp_path / ("round-%d" % round_no)
        barrier, queue = ctx.Barrier(12), ctx.Queue()
        procs = [ctx.Process(target=contender, args=(barrier, directory, "r%d" % n, queue))
                 for n in range(12)]
        for p in procs:
            p.start()
        granted = sum(1 for _ in procs if queue.get(timeout=30))
        for p in procs:
            p.join()
        assert granted == 5, "round %d granted %d" % (round_no, granted)
        assert len(slots.live(directory)) == 5


def test_unique_run_id_under_concurrency(tmp_path):
    import multiprocessing
    from ao_helpers import make_repo
    from agent_orchestrator_lib import runs
    repo = make_repo(tmp_path)
    ctx = multiprocessing.get_context("fork")

    def contender(barrier, queue):
        barrier.wait()
        queue.put(runs.reserve_run_id(repo, 4, 2, "agent-code-worker"))

    barrier, queue = ctx.Barrier(12), ctx.Queue()
    procs = [ctx.Process(target=contender, args=(barrier, queue)) for _ in range(12)]
    for p in procs:
        p.start()
    ids = [queue.get(timeout=30) for _ in procs]
    for p in procs:
        p.join()
    assert len(set(ids)) == 12
    assert sorted(ids) == sorted("4-2-agent-code-worker-r%d" % n for n in range(1, 13))


def test_dead_waiter_with_live_worker_keeps_slot(tmp_path):
    slots.acquire(tmp_path, "a", _dead_pid())
    assert slots.live(tmp_path) == []
    slots.acquire(tmp_path, "b", _dead_pid())
    slots.set_pid(tmp_path, "b", worker_pid=os.getpid())
    assert slots.live(tmp_path) == ["b"]
    slots.set_pid(tmp_path, "b", worker_pid=_dead_pid())
    assert slots.live(tmp_path) == []


def test_set_pid_merges_fields(tmp_path):
    slots.acquire(tmp_path, "a", os.getpid())
    slots.set_pid(tmp_path, "a", worker_pid=os.getpid())
    slots.set_pid(tmp_path, "a", pid=os.getpid())
    data = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert data["worker_pid"] == os.getpid() and data["pid"] == os.getpid()


def test_unreadable_young_slot_is_kept_old_one_dropped(tmp_path):
    young = tmp_path / "half.json"
    young.write_text("{\"run_id\": ", encoding="utf-8")
    assert "half" in slots.live(tmp_path)
    assert young.exists()
    old = time.time() - 120
    os.utime(str(young), (old, old))
    assert slots.live(tmp_path) == []
    assert not young.exists()
