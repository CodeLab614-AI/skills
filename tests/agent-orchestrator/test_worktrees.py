from __future__ import annotations

import subprocess
from pathlib import Path

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import cli_json, make_repo, run_cli


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), check=True,
                          capture_output=True, text=True).stdout.strip()


def issue_repo(tmp, name="repo"):
    repo = make_repo(tmp, name)
    git(repo, "branch", "feat/8-x")
    git(repo, "checkout", "feat/8-x")
    return repo


def test_start_creates_worktree_and_branch(home, tmp_path):
    from agent_orchestrator_lib import worktrees

    repo = issue_repo(tmp_path)
    wt = worktrees.task_start(repo, "feat/8-x", 8, 1)
    assert wt == repo.parent / ".agent-worktrees" / "repo" / "8-1"
    assert wt.is_dir()
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD") == "agent/8-1"
    assert git(repo, "rev-parse", "agent/8-1") == git(repo, "rev-parse", "feat/8-x")


def test_merge_lands_on_issue_branch(home, tmp_path):
    from agent_orchestrator_lib import worktrees

    repo = issue_repo(tmp_path)
    wt = worktrees.task_start(repo, "feat/8-x", 8, 1)
    (wt / "a.txt").write_text("a\n", encoding="utf-8")
    sha = worktrees.task_merge(repo, "feat/8-x", 8, 1, "feat: add a")
    assert sha == git(repo, "rev-parse", "feat/8-x")
    assert (repo / "a.txt").exists()
    assert len(git(repo, "rev-list", "--parents", "-n1", sha).split()) == 3  # no-ff merge
    assert not wt.exists()
    assert git(repo, "branch", "--list", "agent/8-1") == ""


def test_refuses_main(home, tmp_path):
    repo = make_repo(tmp_path)
    for cmd in (["task-start", "--issue", "8", "--task", "1", "--branch", "main"],
                ["task-merge", "--issue", "8", "--task", "1", "--branch", "main",
                 "--message", "m"]):
        proc = _cli_in(repo, *cmd)
        assert proc.returncode == 2
        assert cli_json(proc)["error"]["code"] == "on_main"


def _cli_in(repo, *args):
    import os
    old = os.getcwd()
    os.chdir(str(repo))
    try:
        return run_cli(*args)
    finally:
        os.chdir(old)


def test_refuses_default_branch_name(home, tmp_path):
    repo = make_repo(tmp_path)
    git(repo, "branch", "-m", "main", "trunk")
    git(repo, "push", "-u", "origin", "trunk")
    git(repo, "remote", "set-head", "origin", "trunk")
    proc = _cli_in(repo, "task-start", "--issue", "8", "--task", "1", "--branch", "trunk")
    assert proc.returncode == 2
    assert cli_json(proc)["error"]["code"] == "on_main"


def test_conflict_leaves_state(home, tmp_path):
    from agent_orchestrator_lib import worktrees
    from agent_orchestrator_lib.errors import BlockedError

    repo = issue_repo(tmp_path)
    wt = worktrees.task_start(repo, "feat/8-x", 8, 1)
    (wt / "f.txt").write_text("task\n", encoding="utf-8")
    (repo / "f.txt").write_text("issue\n", encoding="utf-8")
    git(repo, "add", "f.txt")
    git(repo, "commit", "-m", "issue side")
    try:
        worktrees.task_merge(repo, "feat/8-x", 8, 1, "feat: task")
    except BlockedError as exc:
        assert exc.code == "merge_conflict"
    else:
        raise AssertionError("expected merge_conflict")
    assert wt.is_dir()
    assert git(repo, "branch", "--list", "agent/8-1") != ""
    assert git(repo, "status", "--porcelain") == ""
    assert (repo / "f.txt").read_text(encoding="utf-8") == "issue\n"


def test_two_parallel_tasks_do_not_mix(home, tmp_path):
    from agent_orchestrator_lib import worktrees

    repo = issue_repo(tmp_path)
    w1 = worktrees.task_start(repo, "feat/8-x", 8, 1)
    w2 = worktrees.task_start(repo, "feat/8-x", 8, 2)
    assert w1 != w2
    (w1 / "one.txt").write_text("1\n", encoding="utf-8")
    (w2 / "two.txt").write_text("2\n", encoding="utf-8")
    assert not (w1 / "two.txt").exists() and not (w2 / "one.txt").exists()
    worktrees.task_merge(repo, "feat/8-x", 8, 1, "feat: one")
    worktrees.task_merge(repo, "feat/8-x", 8, 2, "feat: two")
    assert (repo / "one.txt").exists() and (repo / "two.txt").exists()


def test_repo_path_with_spaces(home, tmp_path):
    repo = issue_repo(tmp_path / "mi carpeta ñandú", "repo ñ")
    proc = _cli_in(repo, "task-start", "--issue", "8", "--task", "1", "--branch", "feat/8-x")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    wt = Path(cli_json(proc)["worktree"])
    assert wt.is_dir()
    (wt / "x.txt").write_text("x\n", encoding="utf-8")
    proc = _cli_in(repo, "task-merge", "--issue", "8", "--task", "1", "--branch", "feat/8-x",
                   "--message", "feat: x")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (repo / "x.txt").exists()
    assert not wt.exists()
