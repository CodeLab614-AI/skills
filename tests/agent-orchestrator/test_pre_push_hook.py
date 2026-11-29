"""Layer 2: the git pre-push hook installed by `init` rejects any push to refs/heads/main."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import cli_json, make_repo, run_cli

MSG = "agent-orchestrator: push a la rama principal rechazado"


def git(repo, *args, check=True, shell=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if shell:
        return subprocess.run(["sh", "-c", args[0]], cwd=str(repo), capture_output=True, text=True, env=env)
    res = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, env=env)
    if check:
        assert res.returncode == 0, res.stderr
    return res


def origin_main(repo):
    origin = Path(git(repo, "config", "remote.origin.url").stdout.strip())
    return subprocess.run(["git", "-C", str(origin), "rev-parse", "refs/heads/main"], capture_output=True, text=True).stdout.strip()


def commit(repo, name):
    (repo / name).write_text(name, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-m", name)


@pytest.fixture
def repo(home, tmp_path):
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path)
    git(r, "push", "origin", "main")           # origin has main before the hook exists
    git(r, "checkout", "-b", "feat/x", "--track", "origin/main")
    commit(r, "work.txt")
    init_project.init(r, tmp_path / "no-templates")
    return r


def _rejected(repo, res):
    before = origin_main(repo)
    return res.returncode != 0 and MSG in res.stderr + res.stdout, before


def test_explicit_refspec_to_main_rejected(repo):
    before = origin_main(repo)
    res = git(repo, "push", "origin", "HEAD:main", check=False)
    assert res.returncode != 0 and MSG in res.stderr
    assert origin_main(repo) == before


@pytest.mark.parametrize("variant", ["upstream", "remote_push"])
def test_push_without_refspec_resolved_by_config_rejected(repo, variant):
    if variant == "upstream":
        git(repo, "config", "push.default", "upstream")
    else:
        git(repo, "config", "remote.origin.push", "HEAD:main")
    before = origin_main(repo)
    for cmd in (["push"], ["push", "origin"]):
        res = git(repo, *cmd, check=False)
        assert res.returncode != 0 and MSG in res.stderr, cmd
    assert origin_main(repo) == before


def test_substitution_in_double_quotes_rejected(repo):
    before = origin_main(repo)
    res = git(repo, 'echo "$(git push origin HEAD:main)"', shell=True)
    assert MSG in res.stderr
    assert origin_main(repo) == before


def test_checkout_main_then_push_rejected(repo):
    git(repo, "checkout", "main")
    commit(repo, "on-main.txt")
    before = origin_main(repo)
    res = git(repo, "git push origin HEAD", shell=True)
    assert MSG in res.stderr and origin_main(repo) == before


def test_variable_branch_rejected(repo):
    git(repo, "checkout", "main")
    commit(repo, "on-main2.txt")
    before = origin_main(repo)
    res = git(repo, "BR=main; git push origin $BR", shell=True)
    assert MSG in res.stderr and origin_main(repo) == before


def test_no_verify_cannot_skip_nothing_to_chain_but_feature_push_works(repo):
    res = git(repo, "push", "-u", "origin", "feat/x", check=False)
    assert res.returncode == 0, res.stderr


def test_delete_main_rejected(repo):
    res = git(repo, "push", "origin", ":main", check=False)
    assert res.returncode != 0 and MSG in res.stderr


def test_idempotent_and_executable(home, tmp_path):
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path)
    first = init_project.init(r, tmp_path / "x")
    hook = r / ".git" / "hooks" / "pre-push"
    assert first.hook == "installed" and hook.is_file() and os.access(hook, os.X_OK)
    text = hook.read_text(encoding="utf-8")
    second = init_project.init(r, tmp_path / "x")
    assert second.hook == "kept" and hook.read_text(encoding="utf-8") == text
    assert not (r / ".git" / "hooks" / "pre-push.agent-orchestrator-chained").exists()


def test_existing_hook_is_chained(home, tmp_path):
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path)
    git(r, "push", "origin", "main")
    hooks = r / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    old = hooks / "pre-push"
    old.write_text('#!/bin/sh\ncat > "$0.seen"\necho chained-ran >&2\nexit "${CHAIN_EXIT:-0}"\n', encoding="utf-8")
    old.chmod(0o755)
    assert init_project.init(r, tmp_path / "x").hook == "chained"
    chained = hooks / "pre-push.agent-orchestrator-chained"
    assert chained.is_file() and "chained-ran" in chained.read_text(encoding="utf-8")
    assert init_project.init(r, tmp_path / "x").hook == "kept"
    assert chained.read_text(encoding="utf-8").count("chained-ran") == 1
    git(r, "checkout", "-b", "feat/y")
    res = git(r, "push", "origin", "feat/y", check=False)
    assert res.returncode == 0 and "chained-ran" in res.stderr
    assert "refs/heads/feat/y" in (hooks / "pre-push.agent-orchestrator-chained.seen").read_text(encoding="utf-8")
    # the chained hook can refuse too
    env_res = subprocess.run(["git", "push", "origin", "HEAD:feat/z"], cwd=str(r), capture_output=True, text=True,
                             env={**os.environ, "CHAIN_EXIT": "3"})
    assert env_res.returncode != 0


def test_respects_core_hooks_path(home, tmp_path):
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path)
    git(r, "config", "core.hooksPath", ".githooks")
    res = init_project.init(r, tmp_path / "x")
    assert res.hook == "installed"
    assert (r / ".githooks" / "pre-push").is_file()
    assert not (r / ".git" / "hooks" / "pre-push").exists()
    git(r, "push", "origin", "main", check=False)
    out = git(r, "push", "origin", "main", check=False)
    assert MSG in out.stderr


def test_cli_init_reports_hook(home, tmp_path):
    r = make_repo(tmp_path)
    data = cli_json(run_cli("init", "--repo", str(r)))
    assert data["hook"] == "installed" and data["hook_path"].endswith("pre-push")


def test_init_outside_a_repo_does_not_fail(home, tmp_path):
    from agent_orchestrator_lib import init_project
    plain = tmp_path / "plain"
    plain.mkdir()
    assert init_project.init(plain, tmp_path / "x").hook == "skipped"


# ---- round 2: the main branch is not always called main --------------------------------------------

def _repo_with_trunk(tmp_path, name, branch):
    """A repo whose principal branch is `branch`, origin bare, origin/HEAD set when branch is not main/master."""
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path, name)
    git(r, "branch", "-m", branch)
    git(r, "push", "-u", "origin", branch)
    git(r, "remote", "set-head", "origin", branch)
    git(r, "checkout", "-b", "feat/x")
    commit(r, "work.txt")
    init_project.init(r, tmp_path / "no-templates")
    return r


def _origin_ref(repo, ref):
    origin = Path(git(repo, "config", "remote.origin.url").stdout.strip())
    return subprocess.run(["git", "-C", str(origin), "rev-parse", ref], capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("branch", ["master", "trunk"])
def test_principal_branch_with_another_name_rejected(home, tmp_path, branch):
    r = _repo_with_trunk(tmp_path, "r-" + branch, branch)
    before = _origin_ref(r, "refs/heads/" + branch)
    for spec in ("HEAD:" + branch, "HEAD:refs/heads/" + branch, "+HEAD:" + branch.upper()):
        res = git(r, "push", "origin", spec, check=False)
        assert res.returncode != 0 and "rechazado" in res.stderr, (spec, res.stderr)
    assert _origin_ref(r, "refs/heads/" + branch) == before
    ok = git(r, "push", "origin", "feat/x", check=False)
    assert ok.returncode == 0, ok.stderr


def test_case_insensitive_protected_name(home, tmp_path):
    r = _repo_with_trunk(tmp_path, "r-case", "main")
    res = git(r, "push", "origin", "HEAD:refs/heads/Main", check=False)
    assert res.returncode != 0 and "rechazado" in res.stderr


def test_no_origin_head_protects_main_and_master(home, tmp_path):
    from agent_orchestrator_lib import init_project
    r = make_repo(tmp_path, "r-nohead")
    init_project.init(r, tmp_path / "x")
    git(r, "checkout", "-b", "feat/x")
    commit(r, "w.txt")
    for dest in ("main", "master"):
        res = git(r, "push", "origin", "HEAD:" + dest, check=False)
        assert res.returncode != 0 and "rechazado" in res.stderr, dest


def test_send_pack_is_text_denied(home, tmp_path):
    from agent_orchestrator_lib import guard
    r = make_repo(tmp_path, "r-sp")
    verdict = guard.check_command("git send-pack origin HEAD:refs/heads/main", r)
    assert verdict.allowed is False
    assert guard.check_command("git receive-pack .", r).allowed is False
