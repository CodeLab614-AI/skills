"""Launch a worker with the tool's own headless command, detached, under the slot limit."""
from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from . import cli_registry, paths, proc, runs, slots
from .errors import BlockedError, log_error

PROMPT_NOTE = "Ejecuta la tarea del fichero adjunto."
SLOT_LIMIT = 5
TOOLS = ("claude", "codex", "opencode", "pi", "antigravity")
_GIT_WRITE = ("add", "commit", "push", "reset", "restore", "checkout", "switch", "stash",
              "rebase", "merge", "cherry-pick", "revert", "rm", "mv", "clean", "branch", "tag",
              "worktree", "config", "apply", "am", "update-ref", "notes", "gc")
CLAUDE_DISALLOWED = ["Bash(git %s:*)" % word for word in _GIT_WRITE] + [
    "Bash(sudo:*)", "Bash(rm -rf:*)", "Bash(rm -fr:*)"]
# Git global options before the verb: Claude's `Bash(<prefix>:*)` rules are prefix matches, so
# `git -C <path> <verb>` cannot be matched by verb. The options themselves are denied instead
# (this also blocks read-only `git -C`; workers run inside their worktree and do not need it).
# Not expressible: any other way to reach git (e.g. through `env`, `xargs`, a script). Those are
# covered only by the guard hook (Task 4) and by the worktree isolation.
CLAUDE_DISALLOWED += ["Bash(git %s:*)" % opt for opt in ("-C", "-c", "--git-dir", "--work-tree", "--namespace")]
CLAUDE_DISALLOWED += ["Bash(git --no-pager %s:*)" % word for word in _GIT_WRITE]
_SESSION_KEYS = {
    "claude": ("session_id", "sessionId"),
    "codex": ("thread_id", "session_id"),
    "opencode": ("sessionID", "sessionId", "session_id"),
    "pi": ("session_id", "sessionId", "id"),
    "antigravity": ("conversation_id", "conversationId"),
}


@dataclass
class RunSpec:
    issue: int
    task: Optional[int]
    role: str
    tool: str
    model: str
    effort: Optional[str]
    cwd: Path
    prompt_file: Path


def plugin_root() -> Path:
    """plugins/agent-orchestrator (skill root is plugins/<name>/skills/<skill>)."""
    return paths.skill_root().parent.parent


def build_argv(spec: RunSpec, prompt_file: Path, session_id: Optional[str] = None,
               output_path: Optional[Path] = None) -> List[str]:
    """The tool's headless command. The prompt comes from the file, never a shell string."""
    plugin = plugin_root()
    tool = spec.tool
    if tool == "claude":
        argv = ["claude", "-p", "--model", spec.model]
        if spec.effort:
            argv += ["--effort", spec.effort]
        return argv + ["--session-id", str(session_id), "--permission-mode", "acceptEdits",
                       "--output-format", "json", "--disallowedTools", *CLAUDE_DISALLOWED]
    if tool == "codex":
        argv = ["codex", "exec", "-m", spec.model]
        if spec.effort:
            argv += ["-c", "model_reasoning_effort=%s" % spec.effort]
        return argv + ["-s", "workspace-write", "--json", "-o", str(output_path), "-"]
    if tool == "opencode":
        return ["opencode", "run", "--standalone", "--auto", "--format", "json", "-m", spec.model,
                "-f", str(prompt_file), PROMPT_NOTE]
    if tool == "pi":
        argv = ["pi", "-p", "--mode", "json", "--session-id", str(session_id), "-e",
                str(plugin / "pi" / "extensions" / "worker-guard.ts"), "--model", spec.model]
        if spec.effort:
            argv += ["--thinking", spec.effort]
        return argv + ["@" + str(prompt_file), PROMPT_NOTE]
    if tool == "antigravity":
        text = Path(prompt_file).read_text(encoding="utf-8", errors="replace")
        return ["agy", "--mode", "accept-edits", "--model", spec.model, "--output-format", "json",
                "--print-timeout", "0", "--settings",
                str(plugin / "workers" / "antigravity-settings.json"), "--print", text]
    raise BlockedError("unknown_tool", "Unknown tool: %s (expected one of %s)." % (tool, ", ".join(TOOLS)))


def _stdin_file(tool: str, prompt_file: Path) -> Optional[Path]:
    return Path(prompt_file) if tool in ("claude", "codex") else None


def _env_extra(tool: str) -> dict:
    extra = {"AGENT_ORCHESTRATOR_ROLE": "worker"}
    if tool == "opencode":
        extra["OPENCODE_CONFIG_DIR"] = str(plugin_root() / "workers" / "opencode")
    return extra


def _find(value, keys):
    if isinstance(value, dict):
        for key in keys:
            found = value.get(key)
            if isinstance(found, str) and found:
                return found
        for item in value.values():
            found = _find(item, keys)
            if found:
                return found
    elif isinstance(value, list):
        for item in value:
            found = _find(item, keys)
            if found:
                return found
    return None


def extract_session_id(tool: str, text: str) -> Optional[str]:
    """First session/thread id in the tool's output (JSONL events or one JSON document)."""
    keys = _SESSION_KEYS.get(tool, ("session_id",))
    candidates = []
    try:
        candidates.append(json.loads(text))
    except ValueError:
        pass
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                candidates.append(json.loads(line))
            except ValueError:
                continue
    for item in candidates:
        found = _find(item, keys)
        if found:
            return found
    return None


def launch(spec: RunSpec) -> runs.RunRecord:
    """Take a slot, record the run and start the detached waiter that runs the worker."""
    repo = Path(spec.cwd)
    build_argv(spec, spec.prompt_file, "x", Path("x"))  # unknown tool refused before anything is reserved
    state = paths.repo_state(repo)
    slot_dir = state / "slots"
    with slots.lock(slot_dir):  # count, reserve the run id and take the slot as one step
        run_id = runs.reserve_run_id(repo, spec.issue, spec.task, spec.role)
        if not slots.acquire(slot_dir, run_id, os.getpid(), SLOT_LIMIT, locked=True):
            runs.discard(repo, run_id)
            raise BlockedError("slots_full", "%d workers are already running in this repo; wait for one to finish."
                               % SLOT_LIMIT)
    run_dir = runs.runs_dir(repo)
    record = runs.RunRecord(
        run_id=run_id, issue=spec.issue, task=spec.task, role=spec.role, tool=spec.tool,
        model=spec.model, effort=spec.effort, cwd=str(repo), started_at=runs.now_iso(),
        output_path=str(run_dir / ("%s.out" % run_id)))
    try:
        session_id = str(uuid.uuid4()) if spec.tool in ("claude", "pi") else None
        record.session_id = session_id
        argv = build_argv(spec, spec.prompt_file, session_id, run_dir / ("%s.last.md" % run_id))
        stdin = _stdin_file(spec.tool, spec.prompt_file)
        job = {"argv": argv, "stdin": str(stdin) if stdin else None, "cwd": str(repo),
               "env": _env_extra(spec.tool), "out": record.output_path, "tool": spec.tool,
               "session_id": session_id}
        job_path = run_dir / ("%s.job.json" % run_id)
        tmp = job_path.with_name(".%s.%d.tmp" % (run_id, os.getpid()))
        tmp.write_text(json.dumps(job), encoding="utf-8")
        os.replace(str(tmp), str(job_path))
        runs.save(repo, record)
        script = paths.skill_root() / "scripts" / "agent_orchestrator.py"
        waiter = [sys.executable, str(script), "_wait-run", "--run-id", run_id, "--repo", str(repo)]
        record.pid = proc.spawn_detached(waiter, repo, dict(os.environ), run_dir / ("%s.waiter.log" % run_id))
        slots.set_pid(slot_dir, run_id, pid=record.pid)
        runs.save(repo, record)
        return record
    except BaseException as exc:
        record.ended_at = runs.now_iso()
        record.exit_code = None
        record.error = "%s: %s" % (type(exc).__name__, exc)
        try:
            runs.save(repo, record)
        finally:
            slots.release(slot_dir, run_id)
        raise


def wait_run(repo: Path, run_id: str) -> runs.RunRecord:
    """The waiter: run the worker as a child, wait, record the end, free the slot."""
    repo = Path(repo)
    slot_dir = paths.repo_state(repo) / "slots"
    job = json.loads((runs.runs_dir(repo) / ("%s.job.json" % run_id)).read_text(encoding="utf-8"))
    exit_code = None
    session_id = job.get("session_id")
    out = Path(job["out"])
    try:
        env = dict(os.environ)
        env.update(job.get("env") or {})
        code = proc.run_to_file(job["argv"], Path(job["cwd"]), env, out,
                                Path(job["stdin"]) if job.get("stdin") else None,
                                on_start=lambda pid: slots.set_pid(slot_dir, run_id, worker_pid=pid))
        exit_code = code if code >= 0 else None  # killed by a signal: unknown
        if not session_id:
            try:
                session_id = extract_session_id(job["tool"], out.read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                log_error("launcher.session_id", exc)
    finally:
        try:
            record = runs.finish(repo, run_id, exit_code, session_id)
        finally:
            slots.release(slot_dir, run_id)
    return record


# ---- CLI subcommands ----

def _launch_args(parser):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, default=None)
    parser.add_argument("--role", required=True)
    parser.add_argument("--tool", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", default=None)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--prompt-file", required=True)


def _handle_launch(args) -> dict:
    from dataclasses import asdict

    spec = RunSpec(issue=args.issue, task=args.task, role=args.role, tool=args.tool,
                   model=args.model, effort=args.effort, cwd=Path(args.cwd),
                   prompt_file=Path(args.prompt_file))
    if not spec.prompt_file.is_file():
        raise BlockedError("bad_input", "Prompt file not found: %s" % args.prompt_file)
    build_argv(spec, spec.prompt_file, "x", Path("x"))  # unknown tool refused before a slot is taken
    record = launch(spec)
    return {"ok": True, "run_id": record.run_id, "pid": record.pid, "output_path": record.output_path,
            "record": asdict(record)}


def register(commands: dict) -> None:
    cli_registry.add(commands, "launch", _launch_args, _handle_launch)
