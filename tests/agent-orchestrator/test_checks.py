from __future__ import annotations

import shutil

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import cli_json, fake_bin, make_repo, run_cli

GH_OK = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "gh version 2.98.0 (2026-01-01)"; exit 0; fi
if [ "$1" = "auth" ]; then
  echo "github.com"
  echo "  - Logged in to github.com account x"
  echo "  - Token scopes: 'gist', 'read:org', 'repo'"
  exit 0
fi
exit 0
"""
GH_NOSCOPE = GH_OK.replace("'gist', 'read:org', 'repo'", "'gist', 'read:org'")
REAL_GIT = shutil.which("git")
GIT = "#!/bin/sh\necho 'git version 2.52.0'\n"


def _by_name(checks):
    return {c.name: c for c in checks}


def _github_repo(tmp_path, url="https://github.com/o/r.git"):
    import subprocess
    repo = make_repo(tmp_path)
    subprocess.run(["git", "remote", "set-url", "origin", url], cwd=str(repo), check=True)
    return repo


def test_all_ok_with_fake_tools(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_OK)
    got = _by_name(checks.check_requirements(repo))
    assert set(got) == {"git", "gh", "gh_auth", "gh_scope_repo", "github_remote", "python"}
    assert all(c.ok for c in got.values())
    assert "probado con" in got["gh"].needed


def test_newer_git_is_not_a_failure(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_OK)
    fake_bin(tmp_path, "git", "#!/bin/sh\n"
             "if [ \"$1\" = \"--version\" ]; then echo 'git version 9.9.9'; exit 0; fi\n"
             "exec %s \"$@\"\n" % REAL_GIT)
    got = _by_name(checks.check_requirements(repo))
    assert got["git"].ok and got["git"].found == "9.9.9"


def _only_git_path(tmp_path):
    """PATH with a bin folder that holds only git (resolved before the change)."""
    import os
    real = shutil.which("git")
    fake_bin(tmp_path, "git", "#!/bin/sh\nexec %s \"$@\"\n" % real)
    os.environ["PATH"] = str(tmp_path / "bin")


def test_missing_gh_gives_fix(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    _only_git_path(tmp_path)
    got = _by_name(checks.check_requirements(repo))
    assert got["gh"].found == "no encontrado"
    assert not got["gh"].ok and got["gh"].fix
    assert not got["gh_auth"].ok and not got["gh_scope_repo"].ok


def test_missing_git_gives_fix(home, tmp_path):
    import os
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    (tmp_path / "empty").mkdir()
    os.environ["PATH"] = str(tmp_path / "empty")
    got = _by_name(checks.check_requirements(repo))
    assert not got["git"].ok and got["git"].fix
    assert not got["github_remote"].ok


def test_gh_auth_without_session(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", "#!/bin/sh\n"
             "if [ \"$1\" = \"--version\" ]; then echo 'gh version 2.98.0'; exit 0; fi\n"
             "echo 'You are not logged into any GitHub hosts.' >&2; exit 1\n")
    got = _by_name(checks.check_requirements(repo))
    assert not got["gh_auth"].ok and "sesión" in got["gh_auth"].found
    assert "gh auth login" in got["gh_auth"].fix
    assert not got["gh_scope_repo"].ok


def test_repo_status_scope_is_not_repo(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_OK.replace("'gist', 'read:org', 'repo'",
                                           "'gist', 'repo:status', 'read:org'"))
    got = _by_name(checks.check_requirements(repo))
    assert got["gh_auth"].ok and not got["gh_scope_repo"].ok


def test_old_python_fails(home, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_OK)
    monkeypatch.setattr(checks.sys, "version_info",
                        SimpleNamespace(major=3, minor=8, micro=10), raising=False)
    got = _by_name(checks.check_requirements(repo))
    assert not got["python"].ok and got["python"].found == "3.8.10"


def test_no_repo_scope(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_NOSCOPE)
    got = _by_name(checks.check_requirements(repo))
    assert got["gh_auth"].ok
    assert not got["gh_scope_repo"].ok
    assert "refresh" in got["gh_scope_repo"].fix


def test_non_github_remote(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path, "https://example.com/o/r.git")
    fake_bin(tmp_path, "gh", GH_OK)
    got = _by_name(checks.check_requirements(repo))
    assert not got["github_remote"].ok and got["github_remote"].fix


def test_ssh_github_remote_ok(home, tmp_path):
    from agent_orchestrator_lib import checks

    repo = _github_repo(tmp_path, "git@github.com:o/r.git")
    fake_bin(tmp_path, "gh", GH_OK)
    assert _by_name(checks.check_requirements(repo))["github_remote"].ok


def test_cli_check_json(home, tmp_path):
    repo = _github_repo(tmp_path)
    fake_bin(tmp_path, "gh", GH_OK)
    data = cli_json(run_cli("check", "--repo", str(repo)))
    assert data["ok"] is True
    assert {c["name"] for c in data["checks"]} >= {"git", "gh", "python"}
