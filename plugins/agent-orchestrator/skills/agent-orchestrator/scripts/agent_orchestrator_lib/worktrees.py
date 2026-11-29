"""One git worktree per subtask: agent/<issue>-<task> branched from the issue branch."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from . import cli_registry, proc
from .errors import BlockedError

_PROTECTED = ("main", "master")


def _git(cwd: Path, *args: str):
    return proc.run(["git", *args], cwd=cwd, timeout=120)


def _toplevel(repo: Path) -> Path:
    result = _git(repo, "rev-parse", "--show-toplevel")
    if result.returncode != 0 or not result.stdout.strip():
        raise BlockedError("not_a_repo", "%s is not inside a git repository." % repo)
    return Path(result.stdout.strip())


def _default_branch(repo: Path) -> Optional[str]:
    result = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    name = result.stdout.strip()
    if result.returncode == 0 and name.startswith("origin/"):
        return name[len("origin/"):]
    return None


def _check_branch(repo: Path, issue_branch: str) -> None:
    if issue_branch in _PROTECTED or issue_branch == _default_branch(repo):
        raise BlockedError("on_main", "Refusing to work on %s; use the issue branch." % issue_branch)


def _task_branch(issue: int, task: int) -> str:
    return "agent/%d-%d" % (issue, task)


def worktree_path(repo: Path, issue: int, task: int) -> Path:
    repo = Path(repo)
    return repo.parent / ".agent-worktrees" / repo.name / ("%d-%d" % (issue, task))


def _branch_exists(repo: Path, name: str) -> bool:
    return _git(repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + name).returncode == 0


def task_start(repo: Path, issue_branch: str, issue: int, task: int) -> Path:
    repo = _toplevel(Path(repo))
    _check_branch(repo, issue_branch)
    if not _branch_exists(repo, issue_branch):
        raise BlockedError("no_such_branch", "Branch %s does not exist." % issue_branch)
    branch = _task_branch(issue, task)
    path = worktree_path(repo, issue, task)
    if _branch_exists(repo, branch) or path.exists():
        raise BlockedError("task_exists", "Task %d-%d already has a branch or worktree." % (issue, task))
    path.parent.mkdir(parents=True, exist_ok=True)
    result = _git(repo, "worktree", "add", "-b", branch, str(path), issue_branch)
    if result.returncode != 0:
        raise BlockedError("worktree_failed", result.stderr.strip() or "git worktree add failed")
    return path


def _checkout_of(repo: Path, branch: str) -> Optional[Path]:
    """The worktree that has `branch` checked out, if any."""
    out = _git(repo, "worktree", "list", "--porcelain").stdout
    current: Optional[str] = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            current = line[len("worktree "):]
        elif line == "branch refs/heads/" + branch and current:
            return Path(current)
    return None


def task_merge(repo: Path, issue_branch: str, issue: int, task: int, message: str) -> str:
    repo = _toplevel(Path(repo))
    _check_branch(repo, issue_branch)
    branch = _task_branch(issue, task)
    path = worktree_path(repo, issue, task)
    if not path.is_dir() or not _branch_exists(repo, branch):
        raise BlockedError("no_such_task", "Task %d-%d has no worktree to merge." % (issue, task))
    target = _checkout_of(repo, issue_branch)
    if target is None:
        raise BlockedError("branch_not_checked_out",
                           "Check out %s in the repository before merging." % issue_branch)
    if _git(path, "status", "--porcelain").stdout.strip():
        _git(path, "add", "-A")
        result = _git(path, "commit", "-m", message)
        if result.returncode != 0:
            raise BlockedError("commit_failed", result.stderr.strip() or result.stdout.strip())
    result = _git(target, "merge", "--no-ff", "-m", message, branch)
    if result.returncode != 0:
        _git(target, "merge", "--abort")
        raise BlockedError("merge_conflict",
                           "Merging %s into %s conflicts; worktree and branches kept." % (branch, issue_branch))
    sha = _git(target, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "worktree", "remove", "--force", str(path))
    _git(repo, "branch", "-D", branch)
    return sha


# ---- CLI subcommands ----

def _task_args(parser, with_message=False):
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--task", type=int, required=True)
    parser.add_argument("--branch", required=True)
    if with_message:
        parser.add_argument("--message", required=True)


def _handle_task_start(args) -> dict:
    path = task_start(Path.cwd(), args.branch, args.issue, args.task)
    return {"ok": True, "worktree": str(path), "branch": "agent/%d-%d" % (args.issue, args.task)}


def _handle_task_merge(args) -> dict:
    sha = task_merge(Path.cwd(), args.branch, args.issue, args.task, args.message)
    return {"ok": True, "merge_commit": sha}


def register(commands: dict) -> None:
    cli_registry.add(commands, "task-start", _task_args, _handle_task_start)
    cli_registry.add(commands, "task-merge", lambda p: _task_args(p, True), _handle_task_merge)
