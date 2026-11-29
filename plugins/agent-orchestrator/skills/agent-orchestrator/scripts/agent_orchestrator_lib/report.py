"""Rows and Markdown (Spanish) of the issue metrics report."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from pathlib import Path
from typing import List, Optional, Tuple

from . import cli_registry, errors, issue_window, live_metrics, paths, prices, runs, timeline
from .metrics import antigravity, claude, codex, opencode, pi
from .metrics import model as mm

NO_DATA = "sin datos"
_READERS = {"claude": claude, "codex": codex, "opencode": opencode, "pi": pi,
            "antigravity": antigravity}


@dataclass
class AgentRow:
    role: str
    tool: str
    model: Optional[str] = None
    task: Optional[int] = None
    seconds: Optional[float] = None
    input: Optional[int] = None
    output: Optional[int] = None
    cache_read: Optional[int] = None
    cache_write: Optional[int] = None
    reasoning: Optional[int] = None
    reasoning_note: Optional[str] = None
    cost: Optional[float] = None
    cost_kind: str = "no_data"  # reported | calculated | no_price | no_data
    rounds: Optional[int] = None
    no_data: bool = False


@dataclass
class Totals:
    agent_seconds: float = 0.0
    clock_seconds: float = 0.0
    cost: Optional[float] = None
    cost_incomplete: bool = False
    prices_updated: Optional[str] = None


def _read(tool: str, session_id: Optional[str], home: Path, extra: Optional[dict]):
    if tool not in _READERS:
        return None
    try:
        return _READERS[tool].read(session_id or "", home, extra)
    except Exception as exc:  # noqa: BLE001 - a broken log is «sin datos», never a crash
        errors.log_error("report.read.%s" % tool, exc)
        return None


def _sum(values) -> Optional[int]:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _row(role, tool, default_model, task, events, table, start, window=None):
    """Build a row from events; returns (row, intervals)."""
    agent = [e for e in (events or []) if e.kind == "agent" and e.usage is not None]
    if window is not None:
        lo, hi = window
        agent = [e for e in agent if (lo is None or e.ts >= lo) and (hi is None or e.ts <= hi)]
    if events is None or not agent:
        return AgentRow(role=role, tool=tool, model=default_model, task=task, no_data=True), []
    intervals = timeline.turns(events, start=start)
    if window is not None:
        intervals = timeline.clip(intervals, window)
    models = []
    kinds, amounts = [], []
    disjoint = mm.REASONING_IN_OUTPUT.get(tool) is False
    for e in agent:
        name = e.model or default_model
        if name and name not in models:
            models.append(name)
        amount, kind = prices.cost(e.usage, name, table, reasoning_disjoint=disjoint)
        kinds.append(kind)
        amounts.append(amount)
    if "no_price" in kinds:
        cost, kind = None, "no_price"
    else:
        cost = sum(a for a in amounts if a is not None)
        kind = "reported" if all(k == "reported" for k in kinds) else "calculated"
    reasoning = _sum(e.usage.reasoning for e in agent)
    flag = mm.REASONING_IN_OUTPUT.get(tool)
    note = "no verificado" if (flag is None and tool == "antigravity") else (
        "incluido en salida" if flag is True and reasoning is not None else None)
    if flag is True and reasoning is None:
        note = "en salida"
    row = AgentRow(
        role=role, tool=tool, model=", ".join(models) or default_model, task=task,
        seconds=timeline.seconds(intervals),
        input=_sum(e.usage.input for e in agent), output=_sum(e.usage.output for e in agent),
        cache_read=_sum(e.usage.cache_read for e in agent),
        cache_write=_sum(e.usage.cache_write for e in agent),
        reasoning=reasoning, reasoning_note=note, cost=cost, cost_kind=kind)
    return row, intervals


SUBAGENT_ROLE = "subagente"
# Convention the Orchestrator follows when it launches an in-session subagent:
# description = "T<task> <role>: <short text>", <role> being an agent-*.md role name
# without the "agent-" prefix (code-worker, code-reviewer, docs-worker, ...).
_SUB_DESC = re.compile(r"^T(\d+)\s+((?:code|docs|e2e|unit-test)-(?:worker|reviewer))\b")


def parse_subagent(description: str) -> Tuple[str, Optional[int]]:
    """(role, task) from a subagent description; («subagente», None) if it does not follow the convention."""
    match = _SUB_DESC.match((description or "").strip())
    if not match:
        return SUBAGENT_ROLE, None
    return "agent-" + match.group(2), int(match.group(1))


def _subagent_rows(session_id, home, table, win):
    """One row per in-session subagent with agent events inside the window (Claude Code only).
    Review rounds = human turns the subagent received (its first prompt plus every resumption)."""
    rows, intervals = [], []
    lo, hi = win
    try:
        logs = claude.read_subagents(session_id or "", home)
    except Exception as exc:  # noqa: BLE001
        errors.log_error("report.read.subagents", exc)
        return rows, intervals
    for log in logs:
        inside = [e for e in log.events if e.kind == "agent" and e.usage is not None
                  and (lo is None or e.ts >= lo) and (hi is None or e.ts <= hi)]
        if not inside:
            continue
        role, task = parse_subagent(log.description)
        first = min(e.ts for e in log.events)
        row, ivs = _row(role, "claude", log.model, task, log.events, table, first, win)
        row.rounds = sum(1 for e in log.events if e.kind == "human") or None
        rows.append(row)
        intervals += ivs
    return rows, intervals


def build(repo: Path, issue: int, home: Path, table: prices.PriceTable) -> Tuple[List[AgentRow], Totals]:
    rows: List[AgentRow] = []
    all_intervals = []
    window = issue_window.read(repo, issue)
    if window and window.get("tool"):
        tool = window["tool"]
        win = (mm.parse_iso(window.get("started_at")), mm.parse_iso(window.get("finished_at")))
        events = _read(tool, window.get("session_id"), home, None)
        row, ivs = _row("Orquestador", tool, None, None, events, table, None, win)
        rows.append(row)
        all_intervals += ivs
        if tool == "claude":
            sub_rows, sub_ivs = _subagent_rows(window.get("session_id"), home, table, win)
            rows += sub_rows
            all_intervals += sub_ivs
    records = runs.list_runs(repo, issue)
    counts: dict = {}
    for rec in records:
        counts[(rec.task, rec.role)] = counts.get((rec.task, rec.role), 0) + 1
    seen = set()
    for rec in records:
        extra = {"output_path": rec.output_path, "model": rec.model}
        events = _read(rec.tool, rec.session_id, home, extra)
        row, ivs = _row(rec.role, rec.tool, rec.model, rec.task, events, table,
                        mm.parse_iso(rec.started_at))
        key = (rec.task, rec.role)
        if key not in seen:
            seen.add(key)
            row.rounds = counts[key]
        rows.append(row)
        all_intervals += ivs
    known = [r for r in rows if not r.no_data]
    totals = Totals(
        agent_seconds=sum(r.seconds or 0 for r in known),
        clock_seconds=timeline.seconds(timeline.union(all_intervals)),
        cost=sum(r.cost for r in known if r.cost is not None) if any(r.cost is not None for r in known) else None,
        cost_incomplete=any(r.no_data or r.cost is None for r in rows),
        prices_updated=table.updated)
    return rows, totals


def fmt_time(value: Optional[float]) -> str:
    if value is None:
        return NO_DATA
    total = int(round(value))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if hours:
        parts.append("%d h" % hours)
    if minutes:
        parts.append("%d min" % minutes)
    if secs or not parts:
        parts.append("%d s" % secs)
    return " ".join(parts)


def _num(value: Optional[int]) -> str:
    return NO_DATA if value is None else "{:,}".format(value)


def _money(value: float) -> str:
    return "$%.4f" % value


def _cost(row: AgentRow) -> str:
    if row.no_data:
        return NO_DATA
    if row.cost_kind == "no_price" or row.cost is None:
        return "sin precio"
    return "%s (%s)" % (_money(row.cost), "reportado" if row.cost_kind == "reported" else "calculado")


def _cost_cell(row: AgentRow) -> str:
    text = _cost(row)
    if not row.no_data and row.reasoning_note == "no verificado":
        text += " (no verificado)"  # reasoning may not be included in the output count
    return text


def _reasoning(row: AgentRow) -> str:
    if row.no_data:
        return NO_DATA
    if row.reasoning is None:
        return row.reasoning_note or NO_DATA
    return "%s (%s)" % (_num(row.reasoning), row.reasoning_note) if row.reasoning_note else _num(row.reasoning)


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render(issue: int, rows: List[AgentRow], totals: Totals) -> str:
    head = ["Agente (rol)", "Herramienta", "Modelo", "Tarea", "Tiempo de trabajo", "Entrada", "Salida",
            "Caché leída", "Caché escrita", "Razonamiento", "Costo", "Vueltas de revisión"]
    lines = ["## Métricas del issue #%d" % issue, "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        nd = r.no_data
        cells = [r.role, r.tool, r.model or NO_DATA, "—" if r.task is None else str(r.task),
                 NO_DATA if nd else fmt_time(r.seconds),
                 NO_DATA if nd else _num(r.input), NO_DATA if nd else _num(r.output),
                 NO_DATA if nd else _num(r.cache_read), NO_DATA if nd else _num(r.cache_write),
                 _reasoning(r), _cost_cell(r), "—" if r.rounds is None else str(r.rounds)]
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    if totals.cost is None:
        cost = NO_DATA
    else:
        cost = _money(totals.cost)
        if totals.cost_incomplete:
            cost += " (incompleto: hay agentes sin precio o sin datos)"
    lines += ["", "- Tiempo sumado de los agentes: %s" % fmt_time(totals.agent_seconds),
              "- Tiempo de reloj del issue: %s" % fmt_time(totals.clock_seconds),
              "- Costo total: %s" % cost, "",
              "_Costo calculado con precios del %s; con suscripción equivale a precio de API._"
              % (totals.prices_updated or NO_DATA), ""]
    return "\n".join(lines)


# ---- CLI subcommands ----

def _metrics_args(parser):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--post", action="store_true")
    parser.add_argument("--prices", default=None)
    cli_registry.configure_repo(parser)


def _handle_metrics(args) -> dict:
    if not args.out and not args.post:
        raise errors.BlockedError("bad_input", "metrics needs --out <file> and/or --post.")
    table = prices.load(Path(args.prices) if args.prices else paths.skill_root() / "scripts" / "prices.json")
    rows, totals = build(Path(args.repo), args.issue, Path.home(), table)
    text = render(args.issue, rows, totals)
    result = {"ok": True, "rows": len(rows)}
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        result["out"] = str(out)
    if args.post:
        result["posted"] = live_metrics.post(Path(args.repo), args.issue, text)
    return result


def register(commands: dict) -> None:
    cli_registry.add(commands, "metrics", _metrics_args, _handle_metrics)
