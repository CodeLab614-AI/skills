from __future__ import annotations

import os
import subprocess
import sys

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import cli_json, fake_bin, make_repo, run_cli


def test_unknown_subcommand_exits_2(home):
    proc = run_cli("nope")
    assert proc.returncode == 2
    data = cli_json(proc)
    assert data["ok"] is False
    assert data["error"]["code"] == "unknown_command"


def test_repo_state_inside_git_dir(home, tmp_path):
    from agent_orchestrator_lib import paths

    repo = make_repo(tmp_path)
    assert paths.repo_state(repo) == repo / ".git" / "agent-orchestrator"


def test_repo_state_from_worktree_uses_main_repo(home, tmp_path):
    from agent_orchestrator_lib import paths

    repo = make_repo(tmp_path)
    wt = tmp_path / "wt"
    subprocess.run(["git", "worktree", "add", "-b", "side", str(wt)], cwd=str(repo),
                   check=True, capture_output=True)
    assert paths.repo_state(wt) == repo / ".git" / "agent-orchestrator"


def test_state_home_default_and_override(home):
    from agent_orchestrator_lib import paths

    assert paths.state_home() == home.state
    del os.environ["AGENT_ORCHESTRATOR_HOME"]
    assert paths.state_home() == home.home / ".agent-orchestrator"


def test_skill_root_has_the_cli():
    from agent_orchestrator_lib import paths

    assert (paths.skill_root() / "scripts" / "agent_orchestrator.py").is_file()


def test_log_error_appends_and_never_raises(home):
    from agent_orchestrator_lib import errors, paths

    errors.log_error("somewhere", RuntimeError("boom"))
    errors.log_error("again", ValueError("bad"))
    lines = (paths.state_home() / "errors.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "somewhere" in lines[0] and "boom" in lines[0]


def test_log_error_swallows_unwritable_home(home):
    from agent_orchestrator_lib import errors

    blocker = home.path / "file"
    blocker.write_text("x", encoding="utf-8")
    os.environ["AGENT_ORCHESTRATOR_HOME"] = str(blocker / "sub")
    errors.log_error("w", RuntimeError("x"))  # must not raise


def test_proc_run_argv_list(tmp_path):
    from agent_orchestrator_lib import proc

    result = proc.run([sys.executable, "-c", "print('ok')"], cwd=tmp_path)
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"


def test_proc_run_does_not_raise_on_failure(tmp_path):
    from agent_orchestrator_lib import proc

    result = proc.run([sys.executable, "-c", "import sys; sys.exit(3)"], cwd=tmp_path)
    assert result.returncode == 3


def test_proc_run_env_and_spaces_in_cwd(tmp_path):
    from agent_orchestrator_lib import proc

    cwd = tmp_path / "mi repo ñ"
    cwd.mkdir()
    code = "import os; print(os.getcwd()); print(os.environ['AO_X'])"
    result = proc.run([sys.executable, "-c", code], cwd=cwd, env={"AO_X": "1"})
    lines = result.stdout.split("\n")
    assert lines[0] == str(cwd.resolve())
    assert lines[1] == "1"


def test_fake_bin_is_found_on_path(home, tmp_path):
    fake_bin(tmp_path, "agent-fake-tool", "#!/bin/sh\necho hi\n")
    out = subprocess.run(["agent-fake-tool"], capture_output=True, text=True)
    assert out.stdout.strip() == "hi"
