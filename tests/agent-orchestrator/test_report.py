"""Issue report: rows from runs and logs, «sin datos», snapshot of the Markdown."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone

import ao_helpers  # noqa: F401
from ao_helpers import cli_json, make_repo, run_cli
from agent_orchestrator_lib import issue_window, prices, report, runs

FIX = ao_helpers.ROOT / "tests" / "agent-orchestrator" / "fixtures" / "metrics"
TABLE = prices.PriceTable(updated="2026-11-28", models={
    "claude-test-1": {"input": 2.0, "output": 10.0, "cache_read": 0.1, "cache_write": 2.5, "per": 1000000}})


def _record(task, role, tool, session, started="2026-11-01T10:00:00Z", model="claude-sonnet-5-5"):
    return runs.RunRecord(run_id="", issue=8, task=task, role=role, tool=tool, model=model, effort=None,
                          cwd="/x", session_id=session, started_at=started)


def _save(repo, record):
    record.run_id = runs.reserve_run_id(repo, record.issue, record.task, record.role)
    runs.save(repo, record)
    return record


def test_missing_logs_show_sin_datos(home, tmp_path):
    repo = make_repo(tmp_path)
    _save(repo, _record(3, "agent-code-worker", "claude", "no-such-session"))
    rows, totals = report.build(repo, 8, home.home, TABLE)
    assert len(rows) == 1 and rows[0].no_data
    md = report.render(8, rows, totals)
    assert "sin datos" in md
    assert "| 0 |" not in md
    assert totals.agent_seconds == 0


def test_rows_from_real_log_and_rounds(home, tmp_path):
    repo = make_repo(tmp_path)
    sid = "sess-1"
    dest = home.home / ".claude" / "projects" / "p" / (sid + ".jsonl")
    dest.parent.mkdir(parents=True)
    shutil.copy(str(FIX / "claude.jsonl"), str(dest))
    _save(repo, _record(3, "agent-code-worker", "claude", sid))
    _save(repo, _record(3, "agent-code-worker", "claude", "gone"))
    _save(repo, _record(3, "agent-code-reviewer", "claude", "gone"))
    rows, _totals = report.build(repo, 8, home.home, TABLE)
    first = [r for r in rows if r.role == "agent-code-worker"][0]
    assert not first.no_data and first.input and first.output
    assert first.cost_kind == "calculated" and first.cost > 0
    assert first.rounds == 2
    assert [r for r in rows if r.role == "agent-code-reviewer"][0].rounds == 1


def test_orchestrator_antigravity_is_sin_datos(home, tmp_path):
    repo = make_repo(tmp_path)
    issue_window.start(repo, 8, "antigravity", "abc")
    rows, _ = report.build(repo, 8, home.home, TABLE)
    assert rows[0].role == "Orquestador" and rows[0].no_data


def test_issue_window_roundtrip(tmp_path):
    repo = make_repo(tmp_path)
    w = issue_window.start(repo, 8, "claude", "s1")
    assert w["finished_at"] is None
    again = issue_window.start(repo, 8, "claude", "s2")
    assert again["started_at"] == w["started_at"] and again["session_id"] == "s2"
    assert issue_window.finish(repo, 8)["finished_at"]


def test_cli_issue_window_and_metrics(home, tmp_path):
    repo = make_repo(tmp_path)
    out = tmp_path / "r.md"
    p = run_cli("issue-window", "start", "--issue", "8", "--tool", "claude", "--session-id", "s1",
                "--repo", str(repo))
    assert cli_json(p)["ok"] is True
    assert cli_json(run_cli("issue-window", "finish", "--issue", "8", "--repo", str(repo)))["ok"] is True
    p = run_cli("metrics", "--issue", "8", "--out", str(out), "--repo", str(repo))
    assert cli_json(p)["ok"] is True
    assert out.read_text(encoding="utf-8").startswith("## Métricas del issue #8")


def test_report_snapshot():
    rows = [
        report.AgentRow(role="Orquestador", tool="claude", model="claude-sonnet-5-5", task=None, seconds=125.0,
                        input=1000, output=2000, cache_read=3000, cache_write=4000, reasoning=None,
                        reasoning_note="en salida", cost=0.0123, cost_kind="calculated", rounds=None),
        report.AgentRow(role="agent-code-worker", tool="opencode", model="x", task=3, seconds=3903.0,
                        input=1234567, output=10, cache_read=0, cache_write=0, reasoning=5,
                        reasoning_note=None, cost=1.5, cost_kind="reported", rounds=2),
        report.AgentRow(role="agent-code-reviewer", tool="antigravity", model="y", task=3, seconds=60.0,
                        input=1, output=2, cache_read=3, cache_write=None, reasoning=7,
                        reasoning_note="no verificado", cost=None, cost_kind="no_price", rounds=1),
        report.AgentRow(role="agent-docs-worker", tool="pi", model="z", task=4, no_data=True),
    ]
    totals = report.Totals(agent_seconds=4088.0, clock_seconds=3960.0, cost=1.5123, cost_incomplete=True,
                           prices_updated="2026-11-28")
    expected = (
        "## Métricas del issue #8\n\n"
        "| Agente (rol) | Herramienta | Modelo | Tarea | Tiempo de trabajo | Entrada | Salida | Caché leída "
        "| Caché escrita | Razonamiento | Costo | Vueltas de revisión |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        "| Orquestador | claude | claude-sonnet-5-5 | — | 2 min 5 s | 1,000 | 2,000 | 3,000 | 4,000 "
        "| en salida | $0.0123 (calculado) | — |\n"
        "| agent-code-worker | opencode | x | 3 | 1 h 5 min 3 s | 1,234,567 | 10 | 0 | 0 | 5 "
        "| $1.5000 (reportado) | 2 |\n"
        "| agent-code-reviewer | antigravity | y | 3 | 1 min | 1 | 2 | 3 | sin datos | 7 (no verificado) "
        "| sin precio (no verificado) | 1 |\n"
        "| agent-docs-worker | pi | z | 4 | sin datos | sin datos | sin datos | sin datos | sin datos "
        "| sin datos | sin datos | — |\n\n"
        "- Tiempo sumado de los agentes: 1 h 8 min 8 s\n"
        "- Tiempo de reloj del issue: 1 h 6 min\n"
        "- Costo total: $1.5123 (incompleto: hay agentes sin precio o sin datos)\n\n"
        "_Costo calculado con precios del 2026-11-28; con suscripción equivale a precio de API._\n")
    assert report.render(8, rows, totals) == expected


def _sub_files(home, session, agent_id, description, lines):
    folder = home.home / ".claude/projects/p" / session / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ("agent-%s.jsonl" % agent_id)).write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    (folder / ("agent-%s.meta.json" % agent_id)).write_text(
        json.dumps({"description": description, "model": "sonnet"}), encoding="utf-8")


def _turn(t0, t1, mid, prompt="go"):
    usage = {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return [{"type": "user", "timestamp": t0, "message": {"role": "user", "content": prompt}},
            {"type": "assistant", "timestamp": t1,
             "message": {"id": mid, "model": "claude-test-1", "usage": usage}}]


def test_subagent_rows_in_report(home, tmp_path):
    repo = make_repo(tmp_path)
    issue_window.start(repo, 8, "claude", "orq-1")
    win = issue_window.read(repo, 8)
    # window opens now; subagent events must fall after it
    base = datetime.fromisoformat(win["started_at"].replace("Z", "+00:00"))
    def iso(sec):
        return datetime.fromtimestamp(base.timestamp() + sec, tz=timezone.utc).isoformat()
    _sub_files(home, "orq-1", "w1", "T3 code-worker: x",
               _turn(iso(10), iso(70), "a") + _turn(iso(100), iso(130), "b"))
    _sub_files(home, "orq-1", "r1", "revisar cosa", _turn(iso(20), iso(30), "c"))
    _sub_files(home, "orq-1", "old", "T9 code-worker: viejo",
               _turn(iso(-5000), iso(-4000), "d"))
    rows, totals = report.build(repo, 8, home.home, TABLE)
    sub = {r.role: r for r in rows if r.role != "Orquestador"}
    assert set(sub) == {"agent-code-worker", "subagente"}
    w = sub["agent-code-worker"]
    assert w.task == 3 and w.rounds == 2 and not w.no_data
    assert w.input == 20 and w.output == 40
    assert abs(w.seconds - 90) < 1 and w.cost_kind == "calculated"
    assert sub["subagente"].task is None and abs(sub["subagente"].seconds - 10) < 1


def test_no_subagent_rows_for_other_tools(home, tmp_path):
    repo = make_repo(tmp_path)
    issue_window.start(repo, 8, "codex", "orq-1")
    _sub_files(home, "orq-1", "w1", "T3 code-worker: x", _turn("2030-01-01T00:00:00+00:00", "2030-01-01T00:01:00+00:00", "a"))
    rows, _ = report.build(repo, 8, home.home, TABLE)
    assert [r.role for r in rows] == ["Orquestador"]
