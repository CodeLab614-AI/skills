"""Layer 2 of the main guard: a git `pre-push` hook that rejects any push to refs/heads/main.

The text guard (guard.py) reads the command; this hook sees what git is really about to push, so it
also covers variables, aliases, scripts, `push.default` and anything else the text guard cannot
expand. Undo: delete `pre-push`; if `pre-push.agent-orchestrator-chained` sits next to it, rename it
back to `pre-push`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import proc

MARKER = "agent-orchestrator-pre-push"
CHAINED = "pre-push.agent-orchestrator-chained"

SCRIPT = """#!/bin/sh
# %(marker)s: managed by `agent_orchestrator.py init`.
# Rejects any push whose remote ref is the principal branch (main, master and the branch origin/HEAD
# points to), whatever command started it, then runs the hook that was here before
# (pre-push.agent-orchestrator-chained), if any.
# Undo: delete this file; if the chained file exists, rename it back to pre-push.
input=$(cat)
protected="main master"
default=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null)
if [ -n "$default" ]; then protected="$protected ${default#*/}"; fi
if printf '%%s\n' "$input" | awk -v protected="$protected" '
  BEGIN { n = split(tolower(protected), names, " ") }
  { ref = tolower($3); sub(/^refs\\//, "", ref); sub(/^heads\\//, "", ref)
    for (i = 1; i <= n; i++) if (ref == names[i]) found = 1 }
  END { exit !found }'; then
  echo "agent-orchestrator: push a la rama principal rechazado. Sube solo la rama del issue." >&2
  exit 1
fi
chained="$(dirname "$0")/%(chained)s"
if [ -x "$chained" ]; then
  printf '%%s\n' "$input" | "$chained" "$@" || exit $?
fi
exit 0
""" % {"marker": MARKER, "chained": CHAINED}


@dataclass
class HookResult:
    status: str  # installed | chained | kept | updated | skipped
    path: Optional[Path] = None


def hooks_dir(repo: Path) -> Optional[Path]:
    """core.hooksPath if set (relative to the work tree root), else <git common dir>/hooks."""
    top = proc.run(["git", "rev-parse", "--show-toplevel"], cwd=repo)
    if top.returncode != 0 or not top.stdout.strip():
        return None
    root = Path(top.stdout.strip())
    configured = proc.run(["git", "config", "--get", "core.hooksPath"], cwd=repo).stdout.strip()
    if configured:
        return Path(os.path.expanduser(configured)) if os.path.isabs(os.path.expanduser(configured)) \
            else root / configured
    common = proc.run(["git", "rev-parse", "--git-common-dir"], cwd=repo).stdout.strip()
    if not common:
        return None
    base = Path(common) if os.path.isabs(common) else Path(repo) / common
    return base.resolve() / "hooks"


def _write(path: Path) -> None:
    path.write_text(SCRIPT, encoding="utf-8")
    os.chmod(str(path), 0o755)


def install_pre_push(repo: Path) -> HookResult:
    """Idempotent. An existing foreign pre-push is renamed and chained, never overwritten."""
    directory = hooks_dir(Path(repo))
    if directory is None:
        return HookResult("skipped")
    directory.mkdir(parents=True, exist_ok=True)
    hook = directory / "pre-push"
    if not hook.exists():
        _write(hook)
        return HookResult("installed", hook)
    current = hook.read_text(encoding="utf-8", errors="replace")
    if MARKER in current:
        if current == SCRIPT:
            return HookResult("kept", hook)
        _write(hook)
        return HookResult("updated", hook)
    chained = directory / CHAINED
    if chained.exists():
        return HookResult("skipped", hook)  # never overwrite a hook we did not write
    os.rename(str(hook), str(chained))
    _write(hook)
    return HookResult("chained", hook)
