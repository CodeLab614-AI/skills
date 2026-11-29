"""Run records: <repo state>/runs/<run_id>.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from . import cli_registry, paths
from .errors import BlockedError


@dataclass
class RunRecord:
    run_id: str
    issue: int
    task: Optional[int]
    role: str
    tool: str
    model: str
    effort: Optional[str]
    cwd: str
    session_id: Optional[str] = None
    pid: Optional[int] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    exit_code: Optional[int] = None
    output_path: Optional[str] = None
    error: Optional[str] = None


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def runs_dir(repo: Path) -> Path:
    return paths.repo_state(repo) / "runs"


def _file(repo: Path, run_id: str) -> Path:
    if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        raise BlockedError("bad_input", "Invalid run id.")
    return runs_dir(repo) / ("%s.json" % run_id)


def next_run_id(repo: Path, issue: int, task: Optional[int], role: str) -> str:
    prefix = "%d-%d-%s-r" % (issue, task or 0, role)
    highest = 0
    base = runs_dir(repo)
    if base.is_dir():
        for path in base.glob(prefix + "*.json"):
            tail = path.stem[len(prefix):]
            if tail.isdigit():
                highest = max(highest, int(tail))
    return "%s%d" % (prefix, highest + 1)


def reserve_run_id(repo: Path, issue: int, task: Optional[int], role: str) -> str:
    """Pick the next run id and claim it by exclusive creation of its (empty) record."""
    base = runs_dir(repo)
    base.mkdir(parents=True, exist_ok=True)
    while True:
        run_id = next_run_id(repo, issue, task, role)
        try:
            fd = os.open(str(_file(repo, run_id)), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        return run_id


def discard(repo: Path, run_id: str) -> None:
    """Drop a reserved id that never started."""
    try:
        _file(repo, run_id).unlink()
    except OSError:
        pass


def save(repo: Path, record: RunRecord) -> None:
    path = _file(repo, record.run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.%d.tmp" % (path.stem, os.getpid()))
    tmp.write_text(json.dumps(asdict(record), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(path))


def load(repo: Path, run_id: str) -> RunRecord:
    path = _file(repo, run_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BlockedError("run_not_found", "No run record for %s." % run_id)
    names = {f.name for f in fields(RunRecord)}
    return RunRecord(**{k: v for k, v in data.items() if k in names})


def list_runs(repo: Path, issue: Optional[int] = None) -> List[RunRecord]:
    base = runs_dir(repo)
    result = []
    if base.is_dir():
        for path in sorted(base.glob("*.json")):
            if path.name.endswith(".job.json"):
                continue
            try:
                record = load(repo, path.stem)
            except BlockedError:
                continue
            if issue is None or record.issue == issue:
                result.append(record)
    return result


def finish(repo: Path, run_id: str, exit_code: Optional[int],
           session_id: Optional[str] = None) -> RunRecord:
    """Record the end of a run; exit_code None means killed or unknown."""
    record = load(repo, run_id)
    record.ended_at = now_iso()
    record.exit_code = exit_code
    if session_id:
        record.session_id = session_id
    save(repo, record)
    return record


# ---- CLI subcommands ----

def _runs_args(parser):
    cli_registry.configure_repo(parser)
    parser.add_argument("--issue", type=int, default=None)


def _handle_runs(args) -> dict:
    return {"ok": True, "runs": [asdict(r) for r in list_runs(Path(args.repo), args.issue)]}


def _wait_args(parser):
    parser.add_argument("--run-id", required=True)
    cli_registry.configure_repo(parser)


def _handle_wait_run(args) -> dict:
    from . import launcher  # lazy: launcher imports this module

    record = launcher.wait_run(Path(args.repo), args.run_id)
    return {"ok": True, "run_id": record.run_id, "exit_code": record.exit_code}


def register(commands: dict) -> None:
    cli_registry.add(commands, "runs", _runs_args, _handle_runs)
    cli_registry.add(commands, "_wait-run", _wait_args, _handle_wait_run)  # internal: the detached waiter
