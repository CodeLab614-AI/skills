"""The context a hand-opened chat receives so it starts as the Orchestrator."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Mapping, Optional

from . import cli_registry, errors, paths
from .errors import BlockedError

TOOLS = ("claude", "codex", "antigravity", "opencode", "pi")
MAX_CHARS = 9000
TITLE = "Orquestador"
ROLE_FILE = Path(".agents") / "agents" / "agent-orchestrator.md"


def _project_role(cwd: Path) -> Optional[Path]:
    """The role file of the repository that contains cwd (stops at the first .git)."""
    folder = Path(cwd).resolve()
    for candidate in [folder, *folder.parents]:
        role = candidate / ROLE_FILE
        if role.is_file():
            return role
        if (candidate / ".git").exists():
            return None
    return None


def orchestrator_context(cwd: Path) -> str:
    """Project role file if present, else the bundled template; capped at MAX_CHARS."""
    bundled = paths.skill_root() / "templates" / "agents" / "agent-orchestrator.md"
    role = _project_role(cwd) or bundled
    try:
        text = role.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        if role == bundled:
            raise
        errors.log_error("session-start", exc)
        role = bundled
        text = role.read_text(encoding="utf-8")
    if len(text) <= MAX_CHARS:
        return text
    note = "\n\n[Context cut: the full text is in %s]" % role
    return text[: MAX_CHARS - len(note)] + note


def session_id_of(tool: str, payload: Mapping, cli_session_id: Optional[str] = None) -> Optional[str]:
    if tool in ("claude", "codex"):
        value = payload.get("session_id")
    elif tool == "antigravity":
        value = payload.get("conversationId")
    else:
        value = cli_session_id
    return str(value) if value else None


def render(tool: str, payload: Mapping, env: Mapping[str, str], cwd: Path) -> str:
    """JSON text for the tool; "" for workers. Unknown tool: BlockedError."""
    if tool not in TOOLS:
        raise BlockedError("unknown_tool", "Unknown tool: %s" % tool)
    if env.get("AGENT_ORCHESTRATOR_ROLE") == "worker":
        return ""
    context = orchestrator_context(cwd)
    if tool in ("claude", "codex"):
        spec = {"hookEventName": "SessionStart", "additionalContext": context}
        if tool == "claude":
            spec["sessionTitle"] = TITLE
        out = {"hookSpecificOutput": spec}
    elif tool == "antigravity":
        out = {"injectSteps": [{"systemMessage": {"systemMessage": context}}]}
    else:
        out = {"context": context, "title": TITLE}
    return json.dumps(out, ensure_ascii=False)


# ---- CLI subcommands ----

def _session_start_args(parser):
    parser.add_argument("--tool", default="")
    parser.add_argument("--session-id", default=None)


def _handle_session_start(args) -> dict:
    """Hook entry: prints the tool's own JSON (not the CLI envelope); never fails the session."""
    try:
        from . import sessions

        tool = args.tool
        if tool not in TOOLS:
            raise BlockedError("unknown_tool", "Unknown tool: %s" % tool)
        env = dict(os.environ)
        payload: dict = {}
        if env.get("AGENT_ORCHESTRATOR_ROLE") != "worker" and tool in ("claude", "codex", "antigravity"):
            data = json.loads(sys.stdin.read())
            if not isinstance(data, dict):
                raise ValueError("the hook payload is not a JSON object")
            payload = data
        cwd = Path(payload["cwd"]) if isinstance(payload.get("cwd"), str) and payload["cwd"] else Path.cwd()
        text = render(tool, payload, env, cwd)
        if text:
            try:
                sessions.record_start(tool, session_id_of(tool, payload, args.session_id), cwd)
            except Exception as exc:  # noqa: BLE001 - the chat still starts as the Orchestrator
                errors.log_error("session-start", exc)
            sys.stdout.write(text + "\n")
    except BaseException as exc:  # noqa: BLE001 - a hook must never break the session
        errors.log_error("session-start", exc)
    raise SystemExit(0)


def register(commands: dict) -> None:
    cli_registry.add(commands, "session-start", _session_start_args, _handle_session_start)
