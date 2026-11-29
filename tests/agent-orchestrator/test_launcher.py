"""launch: argv per tool, worker marker, detached waiter, session ids, exit codes."""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from ao_helpers import cli_json, fake_bin, make_repo, run_cli
from agent_orchestrator_lib import launcher, paths, runs, slots
from agent_orchestrator_lib.launcher import RunSpec


def _wait_done(repo: Path, run_id: str, timeout: float = 20.0):
    end = time.time() + timeout
    while time.time() < end:
        rec = runs.load(repo, run_id)
        if rec.ended_at:
            return rec
        time.sleep(0.1)
    raise AssertionError("run %s did not finish" % run_id)


def _launch(repo, tool, cwd=None, model="m1", effort="high", issue=7, task=1, role="agent-code-worker"):
    prompt = Path(repo).parent / "prompt.md"
    prompt.write_text("haz la tarea\n", encoding="utf-8")
    args = ["launch", "--issue", str(issue), "--task", str(task), "--role", role,
            "--tool", tool, "--model", model, "--cwd", str(cwd or repo),
            "--prompt-file", str(prompt)]
    if effort:
        args += ["--effort", effort]
    return run_cli(*args)


def _spec(tool, tmp_path, effort="high"):
    prompt = tmp_path / "p.md"
    prompt.write_text("PROMPT TEXT", encoding="utf-8")
    spec = RunSpec(issue=3, task=2, role="agent-code-worker", tool=tool, model="M", effort=effort,
                   cwd=tmp_path, prompt_file=prompt)
    return spec, prompt


GIT_DENY = launcher.CLAUDE_DISALLOWED


def test_argv_per_tool(tmp_path):
    plugin = launcher.plugin_root()
    out = tmp_path / "x.last.md"
    spec, prompt = _spec("claude", tmp_path)
    assert launcher.build_argv(spec, prompt, session_id="SID", output_path=out) == [
        "claude", "-p", "--model", "M", "--effort", "high", "--session-id", "SID",
        "--permission-mode", "acceptEdits", "--output-format", "json",
        "--disallowedTools", *GIT_DENY]
    assert "Bash(git push:*)" in GIT_DENY and "Bash(git commit:*)" in GIT_DENY
    spec, prompt = _spec("codex", tmp_path)
    assert launcher.build_argv(spec, prompt, session_id=None, output_path=out) == [
        "codex", "exec", "-m", "M", "-c", "model_reasoning_effort=high", "-s", "workspace-write",
        "--json", "-o", str(out), "-"]
    spec, prompt = _spec("opencode", tmp_path)
    assert launcher.build_argv(spec, prompt, session_id=None, output_path=out) == [
        "opencode", "run", "--standalone", "--auto", "--format", "json", "-m", "M",
        "-f", str(prompt), launcher.PROMPT_NOTE]
    spec, prompt = _spec("pi", tmp_path)
    assert launcher.build_argv(spec, prompt, session_id="SID", output_path=out) == [
        "pi", "-p", "--mode", "json", "--session-id", "SID", "-e",
        str(plugin / "pi" / "extensions" / "worker-guard.ts"), "--model", "M", "--thinking", "high",
        "@" + str(prompt), launcher.PROMPT_NOTE]
    spec, prompt = _spec("antigravity", tmp_path)
    assert launcher.build_argv(spec, prompt, session_id=None, output_path=out) == [
        "agy", "--mode", "accept-edits", "--model", "M", "--output-format", "json",
        "--print-timeout", "0", "--settings", str(plugin / "workers" / "antigravity-settings.json"),
        "--print", "PROMPT TEXT"]


def test_effort_omitted_when_none(tmp_path):
    spec, prompt = _spec("claude", tmp_path, effort=None)
    argv = launcher.build_argv(spec, prompt, session_id="S", output_path=tmp_path / "o")
    assert "--effort" not in argv


def test_unknown_tool_refused(tmp_path):
    spec, prompt = _spec("emacs", tmp_path)
    with pytest.raises(Exception) as exc:
        launcher.build_argv(spec, prompt, session_id=None, output_path=tmp_path / "o")
    assert getattr(exc.value, "code", "") == "unknown_tool"


def test_worker_permission_files_are_valid_and_deny_git_writes():
    import json
    plugin = launcher.plugin_root()
    oc = json.loads((plugin / "workers" / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    bash = oc["permission"]["bash"]
    assert bash["*git push*"] == "deny" and bash["*sudo *"] == "deny" and bash["*rm -rf*"] == "deny"
    assert oc["permission"]["external_directory"]["*"] == "deny"
    agy = json.loads((plugin / "workers" / "antigravity-settings.json").read_text(encoding="utf-8"))
    assert "command(git)" in agy["permissions"]["deny"]
    guard = (plugin / "pi" / "extensions" / "worker-guard.ts").read_text(encoding="utf-8")
    assert "git" in guard and "sudo" in guard
    for path in (plugin / "workers" / "opencode" / "opencode.json",
                 plugin / "workers" / "antigravity-settings.json",
                 plugin / "pi" / "extensions" / "worker-guard.ts"):
        assert "/Users/" not in path.read_text(encoding="utf-8")


def test_worker_env_marker(home, tmp_path):
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, "claude", "#!/bin/sh\ncat >/dev/null\nenv\n")
    result = _launch(repo, "claude")
    assert result.returncode == 0, result.stdout + result.stderr
    run_id = cli_json(result)["run_id"]
    assert run_id == "7-1-agent-code-worker-r1"
    rec = _wait_done(repo, run_id)
    assert rec.exit_code == 0
    assert "AGENT_ORCHESTRATOR_ROLE=worker" in Path(rec.output_path).read_text(encoding="utf-8")
    assert not slots.live(paths.repo_state(repo) / "slots")


def test_second_run_gets_next_number(home, tmp_path):
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, "claude", "#!/bin/sh\ncat >/dev/null\n")
    first = cli_json(_launch(repo, "claude"))["run_id"]
    _wait_done(repo, first)
    second = cli_json(_launch(repo, "claude"))["run_id"]
    assert second.endswith("-r2")
    _wait_done(repo, second)


def test_path_with_spaces_and_accents(home, tmp_path):
    base = tmp_path / "mi repo ñ"
    base.mkdir()
    repo = make_repo(base)
    fake_bin(tmp_path, "claude", "#!/bin/sh\ncat >/dev/null\npwd\n")
    result = _launch(repo, "claude")
    assert result.returncode == 0, result.stdout + result.stderr
    rec = _wait_done(repo, cli_json(result)["run_id"])
    assert rec.exit_code == 0
    assert Path(rec.output_path).read_text(encoding="utf-8").strip() == str(repo)


def test_killed_worker_records_unknown_exit(home, tmp_path):
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, "claude", "#!/bin/sh\ncat >/dev/null\nkill -9 $$\n")
    rec = _wait_done(repo, cli_json(_launch(repo, "claude"))["run_id"])
    assert rec.exit_code is None
    assert rec.ended_at
    assert slots.live(paths.repo_state(repo) / "slots") == []


def test_missing_binary_records_failure(home, tmp_path):
    repo = make_repo(tmp_path)
    result = _launch(repo, "pi", model="x")
    run_id = cli_json(result)["run_id"]
    rec = _wait_done(repo, run_id)
    assert rec.exit_code not in (0, None) or rec.exit_code == 127
    assert slots.live(paths.repo_state(repo) / "slots") == []


def test_sixth_launch_refused(home, tmp_path):
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, "claude", "#!/bin/sh\ncat >/dev/null\nsleep 8\n")
    ids = []
    for n in range(5):
        result = _launch(repo, "claude", task=n + 1)
        assert result.returncode == 0, result.stdout
        ids.append(cli_json(result)["run_id"])
    sixth = _launch(repo, "claude", task=9)
    assert sixth.returncode == 2
    assert cli_json(sixth)["error"]["code"] == "slots_full"
    listing = cli_json(run_cli("runs", "--repo", str(repo), "--issue", "7"))
    assert sorted(r["run_id"] for r in listing["runs"]) == sorted(ids)
    for run_id in ids:
        _wait_done(repo, run_id, timeout=30)


SESSION_CASES = {
    "codex": ("#!/bin/sh\ncat >/dev/null\n"
              "echo '{\"type\":\"thread.started\",\"thread_id\":\"0199-aaaa\"}'\n"
              "echo '{\"type\":\"turn.completed\"}'\n", "0199-aaaa"),
    "opencode": ("#!/bin/sh\necho '{\"type\":\"step_start\",\"sessionID\":\"ses_abc\"}'\n", "ses_abc"),
    "antigravity": ("#!/bin/sh\necho '{\"response\":\"ok\",\"conversation_id\":\"conv-1\",\"usage\":{}}'\n",
                    "conv-1"),
}
BINARY = {"codex": "codex", "opencode": "opencode", "antigravity": "agy"}


@pytest.mark.parametrize("tool", sorted(SESSION_CASES))
def test_session_id_parsed_from_output(home, tmp_path, tool):
    script, expected = SESSION_CASES[tool]
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, BINARY[tool], script)
    rec = _wait_done(repo, cli_json(_launch(repo, tool))["run_id"])
    assert rec.exit_code == 0
    assert rec.session_id == expected


@pytest.mark.parametrize("tool,binary", [("claude", "claude"), ("pi", "pi")])
def test_session_id_is_the_uuid_passed(home, tmp_path, tool, binary):
    repo = make_repo(tmp_path)
    fake_bin(tmp_path, binary, "#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' \"$@\"\n")
    rec = _wait_done(repo, cli_json(_launch(repo, tool))["run_id"])
    assert rec.session_id and len(rec.session_id) == 36
    assert rec.session_id in Path(rec.output_path).read_text(encoding="utf-8").split()


def test_extract_session_id_tolerant():
    assert launcher.extract_session_id("codex", "garbage\n{\"msg\":{\"session_id\":\"s1\"}}\n") == "s1"
    assert launcher.extract_session_id("codex", "") is None
    assert launcher.extract_session_id("codex", "{bad json") is None


def test_failed_spawn_closes_record_and_frees_slot(home, tmp_path, monkeypatch):
    from agent_orchestrator_lib import proc
    repo = make_repo(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x", encoding="utf-8")

    def boom(*args, **kwargs):
        raise OSError("no fork for you")

    monkeypatch.setattr(proc, "spawn_detached", boom)
    spec = RunSpec(issue=5, task=1, role="agent-code-worker", tool="claude", model="m", effort=None,
                   cwd=repo, prompt_file=prompt)
    with pytest.raises(OSError):
        launcher.launch(spec)
    rec = runs.load(repo, "5-1-agent-code-worker-r1")
    assert rec.ended_at and rec.exit_code is None and "no fork" in rec.error
    assert slots.live(paths.repo_state(repo) / "slots") == []


def test_refused_launch_leaves_no_record(home, tmp_path):
    repo = make_repo(tmp_path)
    slot_dir = paths.repo_state(repo) / "slots"
    import os
    for n in range(5):
        slots.acquire(slot_dir, "x%d" % n, os.getpid())
    result = _launch(repo, "claude")
    assert result.returncode == 2 and cli_json(result)["error"]["code"] == "slots_full"
    assert runs.list_runs(repo) == []
    assert not list(runs.runs_dir(repo).glob("*"))


PI_DENIED = [
    "git commit -m x", "git -C /tmp/some/repo commit -m x", "git -C '/tmp/mi repo ñ' push",
    "git -c user.name=x commit -m y", "git -c core.hooksPath=/dev/null push origin main",
    "git --no-pager commit", "git --git-dir=/x/.git add .", "git --git-dir /x/.git --work-tree /x reset --hard",
    "cd x && git -C . merge b", "sudo ls", "rm -rf /", "git  -C  .  -c a=b  stash",
]
PI_ALLOWED = ["git status", "git -C /tmp/r log --oneline", "git --no-pager diff", "git -c a=b show HEAD",
              "echo hello", "git diff --stat"]


def _pi_verdicts(commands):
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30)
    match = re.match(r"v(\d+)\.(\d+)", version.stdout.strip())
    if not match or (int(match.group(1)), int(match.group(2))) < (22, 18):
        pytest.skip("node >= 22.18 (native .ts support) is required")
    guard = launcher.plugin_root() / "pi" / "extensions" / "worker-guard.ts"
    script = (
        "const mod = await import(process.argv[1]);\n"
        "let handler; mod.default({ on: (_e, fn) => { handler = fn; } });\n"
        "const out = [];\n"
        "for (const c of JSON.parse(process.argv[2])) {\n"
        "  const r = await handler({ toolName: 'bash', input: { command: c } });\n"
        "  out.push(Boolean(r && r.block));\n}\n"
        "console.log(JSON.stringify(out));\n")
    res = subprocess.run([node, "--input-type=module", "-e", script, guard.as_uri(), json.dumps(commands)],
                         capture_output=True, text=True, timeout=60)
    if "ERR_UNKNOWN_FILE_EXTENSION" in res.stderr:
        pytest.skip("this node cannot import .ts files")
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_pi_guard_denies_git_global_option_variants():
    assert _pi_verdicts(PI_DENIED) == [True] * len(PI_DENIED)


def test_pi_guard_allows_read_only_git():
    assert _pi_verdicts(PI_ALLOWED) == [False] * len(PI_ALLOWED)


def test_claude_and_opencode_cover_global_git_options():
    import json
    assert "Bash(git -C:*)" in launcher.CLAUDE_DISALLOWED
    assert "Bash(git -c:*)" in launcher.CLAUDE_DISALLOWED
    assert "Bash(git --git-dir:*)" in launcher.CLAUDE_DISALLOWED
    oc = json.loads((launcher.plugin_root() / "workers" / "opencode" / "opencode.json")
                    .read_text(encoding="utf-8"))["permission"]["bash"]
    for pattern in ("*git -C * push*", "*git -c * commit*", "*git --* merge*"):
        assert oc[pattern] == "deny"


def test_antigravity_gap_is_documented():
    notes = (launcher.plugin_root() / "workers" / "NOTES.txt").read_text(encoding="utf-8").lower()
    assert "antigravity" in notes and "no verificado" in notes


def test_pi_verdicts_skip_with_old_node(tmp_path):
    fake_bin(tmp_path, "node", "#!/bin/sh\necho v20.0.0\n")
    with pytest.raises(pytest.skip.Exception):
        _pi_verdicts(["git status"])


def test_pi_verdicts_skip_when_node_cannot_load_ts(tmp_path):
    fake_bin(tmp_path, "node", "#!/bin/sh\n"
             "if [ \"$1\" = \"--version\" ]; then echo v24.0.0; exit 0; fi\n"
             "echo 'TypeError [ERR_UNKNOWN_FILE_EXTENSION]: Unknown file extension' >&2\nexit 1\n")
    with pytest.raises(pytest.skip.Exception):
        _pi_verdicts(["git status"])
