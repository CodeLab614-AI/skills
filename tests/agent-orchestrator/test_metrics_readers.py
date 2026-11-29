"""Metrics readers on synthetic fixtures with the real tools' field names."""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import ao_helpers  # noqa: F401  (puts the scripts folder on sys.path)
from agent_orchestrator_lib.metrics import antigravity, claude, codex, opencode, pi
from agent_orchestrator_lib.metrics.model import Event, Usage

FIX = Path(__file__).parent / "fixtures" / "metrics"
SID = "01a224ea-2457-7360-882c-49dd5379ab5d"


def _put(src: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(str(FIX / src), str(dest))
    return dest


def _sum(events, field):
    return sum(getattr(e.usage, field) or 0 for e in events if e.kind == "agent")


def _kinds(events):
    return [e.kind for e in events]


def test_claude_reader_sums_and_human_detection(tmp_path):
    _put("claude.jsonl", tmp_path / ".claude/projects/-some-proj" / (SID + ".jsonl"))
    events = claude.read(SID, tmp_path, {})
    # tool_result user entry is not human; text-part and string entries are
    assert _kinds(events) == ["human", "agent", "agent", "human"]
    assert _sum(events, "input") == 15
    assert _sum(events, "output") == 150
    assert _sum(events, "cache_read") == 3000
    assert _sum(events, "cache_write") == 500
    assert events[1].model == "claude-test-1"
    assert events[1].usage.cost_usd is None


def test_claude_duplicates_counted_once(tmp_path):
    _put("claude.jsonl", tmp_path / ".claude/projects/p" / (SID + ".jsonl"))
    events = claude.read(SID, tmp_path, {})
    assert len([e for e in events if e.kind == "agent"]) == 2


def test_codex_cumulative_to_deltas(tmp_path):
    _put("codex.jsonl", tmp_path / ".codex/sessions/2026/01/01" / ("rollout-2026-01-01T10-00-00-%s.jsonl" % SID))
    events = codex.read(SID, tmp_path, {})
    agent = [e for e in events if e.kind == "agent"]
    assert len(agent) == 2  # repeated identical token_count adds nothing
    assert (agent[0].usage.input, agent[0].usage.cache_read, agent[0].usage.output) == (600, 400, 100)
    assert (agent[1].usage.input, agent[1].usage.cache_read, agent[1].usage.output) == (500, 1000, 80)
    assert agent[1].usage.reasoning == 30
    assert agent[0].model == "codex-test-1"
    # injected AGENTS.md / environment_context messages are not human
    assert _kinds(events) == ["human", "agent", "agent"]
    assert _sum(events, "output") == 180


def test_opencode_reader(tmp_path):
    db = tmp_path / ".local/share/opencode/opencode.db"
    _make_db(db, "ses_x")
    events = opencode.read("ses_x", tmp_path, {})
    assert _kinds(events) == ["human", "agent", "agent"]
    assert _sum(events, "input") == 400
    assert _sum(events, "output") == 50
    assert _sum(events, "cache_read") == 60
    assert _sum(events, "cache_write") == 6
    assert _sum(events, "reasoning") == 9
    assert events[1].usage.cost_usd == 0.5
    assert events[1].model == "oc-test-1"
    assert events[1].ts.year == 2026
    # agent events are stamped with time.completed, not time.created
    assert int(events[1].ts.timestamp() * 1000) == 1767261603000
    assert int(events[2].ts.timestamp() * 1000) == 1767261612000
    assert int(events[0].ts.timestamp() * 1000) == 1767261600000


def _make_db(db: Path, session: str) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE session_message (id text PRIMARY KEY, session_id text NOT NULL, "
                 "type text NOT NULL, seq integer NOT NULL, time_created integer NOT NULL, "
                 "time_updated integer NOT NULL, data text NOT NULL)")
    for i, row in enumerate(json.loads((FIX / "opencode.json").read_text())):
        conn.execute("INSERT INTO session_message VALUES (?,?,?,?,0,0,?)",
                     ("m%d" % i, session, row["type"], row["seq"], json.dumps(row["data"])))
    conn.execute("INSERT INTO session_message VALUES ('other','ses_other','assistant',1,0,0,'{}')")
    conn.commit()
    conn.close()


def test_opencode_db_read_only(tmp_path):
    db = tmp_path / ".local/share/opencode/opencode.db"
    _make_db(db, "ses_x")
    db.chmod(0o444)
    db.parent.chmod(0o555)  # read-only dir: a writable open (journal/wal) would fail
    try:
        before = db.read_bytes()
        assert opencode.read("ses_x", tmp_path, {}) is not None
        assert db.read_bytes() == before
        assert sorted(p.name for p in db.parent.iterdir()) == ["opencode.db"]
    finally:
        db.parent.chmod(0o755)
        db.chmod(0o644)


def test_pi_reader(tmp_path):
    _put("pi.jsonl", tmp_path / ".pi/agent/sessions/--proj--" / ("2026-01-01T10-00-00-000Z_%s.jsonl" % SID))
    events = pi.read(SID, tmp_path, {})
    assert _kinds(events) == ["human", "agent", "agent"]
    assert _sum(events, "input") == 300
    assert _sum(events, "output") == 40
    assert _sum(events, "cache_read") == 50
    assert _sum(events, "cache_write") == 5
    assert _sum(events, "reasoning") == 7
    assert abs(sum(e.usage.cost_usd for e in events if e.kind == "agent") - 0.0143) < 1e-9
    assert events[1].model == "pi-test-1"


def test_antigravity_worker_output(tmp_path):
    out = _put("antigravity.json", tmp_path / "run" / "out.json")
    events = antigravity.read("c1", tmp_path, {"output_path": out})
    assert len(events) == 1
    u = events[0].usage
    assert (u.input, u.output, u.cache_read, u.reasoning) == (400, 60, 80, 11)
    assert u.cache_write is None and u.cost_usd is None


def test_antigravity_orchestrator_is_none(tmp_path):
    assert antigravity.read("c1", tmp_path, {}) is None


@pytest.mark.parametrize("reader", [claude, codex, opencode, pi])
def test_missing_log_returns_none(reader, tmp_path):
    assert reader.read("nope", tmp_path, {}) is None
    assert reader.read("../escape", tmp_path, {}) is None


def test_missing_antigravity_output_returns_none(tmp_path):
    assert antigravity.read("c1", tmp_path, {"output_path": tmp_path / "missing.json"}) is None
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert antigravity.read("c1", tmp_path, {"output_path": bad}) is None


def test_opencode_db_without_session_rows_is_none(tmp_path):
    _make_db(tmp_path / ".local/share/opencode/opencode.db", "ses_x")
    assert opencode.read("ses_unknown", tmp_path, {}) is None


def test_model_types():
    assert Usage().cost_usd is None
    assert Event.__dataclass_fields__["kind"]


def test_reasoning_semantics_declared_per_reader():
    from agent_orchestrator_lib.metrics.model import REASONING_IN_OUTPUT
    assert REASONING_IN_OUTPUT == {"claude": True, "codex": True, "pi": True,
                                   "opencode": False, "antigravity": None}


def test_claude_reader_cache_breakdown_5m_1h(tmp_path):
    _put("claude_cache_1h.jsonl", tmp_path / ".claude/projects/p" / (SID + ".jsonl"))
    events = [e for e in claude.read(SID, tmp_path, {}) if e.kind == "agent"]
    assert events[0].usage.cache_write == 500 and events[0].usage.cache_write_1h == 300
    # no breakdown: everything is 5m, so the 1h part is unknown/absent
    assert events[1].usage.cache_write == 40 and events[1].usage.cache_write_1h is None


def _sub(tmp_path, session, agent_id, description, lines, model="sonnet"):
    folder = tmp_path / ".claude/projects/-some-proj" / session / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ("agent-%s.jsonl" % agent_id)).write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    (folder / ("agent-%s.meta.json" % agent_id)).write_text(
        json.dumps({"agentType": "general-purpose", "description": description, "model": model,
                    "effort": "medium", "finished": True}), encoding="utf-8")


def _sub_lines(t0="2026-01-01T10:00:00.000Z", t1="2026-01-01T10:00:05.000Z"):
    return [
        {"type": "user", "timestamp": t0, "message": {"role": "user", "content": "do it"}},
        {"type": "assistant", "timestamp": t1, "message": {"id": "m1", "model": "claude-test-1", "usage": {
            "input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 4}}},
        {"type": "assistant", "timestamp": t1, "message": {"id": "m1", "model": "claude-test-1", "usage": {
            "input_tokens": 1, "output_tokens": 2, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 4}}},
    ]


def test_claude_read_subagents(tmp_path):
    _sub(tmp_path, SID, "aaa", "T3 code-worker: algo", _sub_lines())
    subs = claude.read_subagents(SID, tmp_path)
    assert len(subs) == 1
    s = subs[0]
    assert (s.agent_id, s.description, s.model) == ("aaa", "T3 code-worker: algo", "sonnet")
    assert _kinds(s.events) == ["human", "agent"]  # dedup by message.id


def test_claude_read_subagents_none_and_unsafe(tmp_path):
    assert claude.read_subagents(SID, tmp_path) == []
    assert claude.read_subagents("../x", tmp_path) == []


def test_parse_subagent_description():
    from agent_orchestrator_lib import report
    assert report.parse_subagent("T3 code-worker: hola") == ("agent-code-worker", 3)
    assert report.parse_subagent("T12 code-reviewer: x") == ("agent-code-reviewer", 12)
    assert report.parse_subagent("T7 worker: x") == ("subagente", None)
    assert report.parse_subagent("algo suelto") == ("subagente", None)
    assert report.parse_subagent("") == ("subagente", None)
