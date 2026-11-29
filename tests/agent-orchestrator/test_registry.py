from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import ROOT, SCRIPTS

SCRIPT = SCRIPTS / "agent_orchestrator.py"
EXPECTED = ["task-start", "task-merge", "check", "init", "launch", "runs", "_wait-run",
            "issue-window", "metrics", "session-start", "guard"]


def _cli():
    spec = importlib.util.spec_from_file_location("ao_cli_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_subcommand_is_registered_exactly_once():
    cli = _cli()
    seen = []
    for mod in cli.load_modules():
        local: dict = {}
        mod.register(local)
        assert local, mod.__name__
        seen.extend(local)
    assert sorted(seen) == sorted(EXPECTED)
    assert len(set(seen)) == len(seen)


def test_global_help_order_is_fixed():
    cli = _cli()
    assert list(cli.load_commands()) == EXPECTED


def test_duplicate_registration_is_refused():
    from agent_orchestrator_lib import cli_registry

    commands: dict = {}
    cli_registry.add(commands, "x", lambda p: None, lambda a: {})
    with pytest.raises(ValueError):
        cli_registry.add(commands, "x", lambda p: None, lambda a: {})


def test_central_file_has_no_subcommand_handlers():
    text = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r'COMMANDS\["', text)
    assert "import_module" not in text and "__import__" not in text


def _broken_copy(tmp_path, module):
    dest = tmp_path / "scripts"
    shutil.copytree(str(SCRIPTS), str(dest), ignore=shutil.ignore_patterns("__pycache__"))
    path = dest / "agent_orchestrator_lib" / (module + ".py")
    path.write_text(path.read_text(encoding="utf-8") + "\ndef broken(:\n", encoding="utf-8")
    return dest / "agent_orchestrator.py"


def _run(script, tmp_path, *args, stdin="{}"):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ORCHESTRATOR_HOME"}
    env["HOME"] = str(home)
    proc = subprocess.run([sys.executable, str(script), *args], env=env, input=stdin,
                          capture_output=True, text=True)
    return proc, home / ".agent-orchestrator" / "errors.log"


@pytest.mark.parametrize("cmd", ["session-start", "guard"])
@pytest.mark.parametrize("module", ["report", "session_start", "guard"])
def test_hooks_survive_a_broken_module(tmp_path, cmd, module):
    script = _broken_copy(tmp_path, module)
    proc, log = _run(script, tmp_path, cmd, "--tool", "claude")
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr and "Traceback" not in proc.stdout
    if module == cmd.replace("-", "_"):
        assert proc.stdout == ""
        assert cmd in log.read_text(encoding="utf-8")


def test_hook_exits_silently_when_errors_module_is_broken(tmp_path):
    script = _broken_copy(tmp_path, "errors")
    for cmd in ("session-start", "guard"):
        proc, _log = _run(script, tmp_path, cmd, "--tool", "claude")
        assert proc.returncode == 0 and proc.stdout == ""


def test_other_commands_report_a_broken_module_as_json(tmp_path):
    script = _broken_copy(tmp_path, "report")
    proc, _log = _run(script, tmp_path, "check", "--repo", str(tmp_path))
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    data = json.loads(proc.stdout)
    assert data["ok"] is False and data["error"]["code"] == "internal_error"
