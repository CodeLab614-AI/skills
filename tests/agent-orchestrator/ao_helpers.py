"""Test helpers: temporary state home, throwaway git repos, fake binaries, CLI runner."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "plugins" / "agent-orchestrator" / "skills" / "agent-orchestrator" / "scripts"
SCRIPT = SCRIPTS / "agent_orchestrator.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


class TempHome:
    """Temporary state root; sets AGENT_ORCHESTRATOR_HOME and HOME while active."""

    KEYS = ("AGENT_ORCHESTRATOR_HOME", "HOME")

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name).resolve()
        self.state = self.path / "state"
        self.home = self.path / "home"
        self.state.mkdir()
        self.home.mkdir()
        self._old: dict = {}

    def __enter__(self) -> "TempHome":
        self._old = {k: os.environ.get(k) for k in self.KEYS}
        os.environ["AGENT_ORCHESTRATOR_HOME"] = str(self.state)
        os.environ["HOME"] = str(self.home)
        return self

    def __exit__(self, *exc) -> None:
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.cleanup()

    def cleanup(self) -> None:
        for p in [self.path, *self.path.rglob("*")]:
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
        self._tmp.cleanup()


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def make_repo(tmp: Path, name: str = "repo") -> Path:
    """A git repo on branch main with one commit and a fake local `origin`."""
    tmp = Path(tmp).resolve()
    origin = tmp / (name + "-origin.git")
    origin.mkdir(parents=True)
    _git(origin, "init", "--bare", "-b", "main")
    repo = tmp / name
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")
    _git(repo, "remote", "add", "origin", str(origin))
    return repo


def fake_bin(tmp: Path, name: str, script: str) -> Path:
    """Write an executable `name` into tmp/bin and prepend that folder to PATH."""
    bindir = Path(tmp) / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    target = bindir / name
    target.write_text(script, encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    path = os.environ.get("PATH", "")
    if str(bindir) not in path.split(os.pathsep):
        os.environ["PATH"] = str(bindir) + os.pathsep + path
    return target


def run_cli(*args: str, stdin: str | None = None,
            env: dict | None = None) -> subprocess.CompletedProcess:
    full_env = dict(os.environ)
    full_env.update(env or {})
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], env=full_env,
        input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
        capture_output=True, text=True,
    )


def cli_json(proc: subprocess.CompletedProcess) -> dict:
    out = proc.stdout.strip()
    return json.loads(out) if out else {}
