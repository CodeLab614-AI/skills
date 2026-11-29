"""Where the orchestrator keeps its state."""
from __future__ import annotations

import os
from pathlib import Path

from . import proc
from .errors import BlockedError


def state_home() -> Path:
    """Per-person state: ~/.agent-orchestrator, or AGENT_ORCHESTRATOR_HOME."""
    override = os.environ.get("AGENT_ORCHESTRATOR_HOME")
    if override:
        return Path(override)
    return Path.home() / ".agent-orchestrator"


def repo_state(repo: Path) -> Path:
    """<git common dir>/agent-orchestrator; a linked worktree shares its main repo's."""
    repo = Path(repo)
    result = proc.run(["git", "rev-parse", "--git-common-dir"], cwd=repo)
    common = result.stdout.strip()
    if result.returncode != 0 or not common:
        raise BlockedError("not_a_repo", "%s is not inside a git repository." % repo)
    common_dir = Path(common)
    if not common_dir.is_absolute():
        common_dir = repo / common_dir
    return common_dir.resolve() / "agent-orchestrator"


def skill_root() -> Path:
    """The folder of this skill (parent of scripts/)."""
    return Path(__file__).resolve().parents[2]
