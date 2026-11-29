"""session-start: context per tool, worker exclusion, bad input, adapters."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ao_helpers import ROOT, SCRIPT, make_repo, run_cli
from agent_orchestrator_lib import paths, session_start, sessions

PLUGIN = ROOT / "plugins" / "agent-orchestrator"
SKILL = PLUGIN / "skills" / "agent-orchestrator"
TOOLS = ["claude", "codex", "antigravity", "opencode", "pi"]


def _no_worker(env=None):
    base = {k: v for k, v in os.environ.items() if k != "AGENT_ORCHESTRATOR_ROLE"}
    base.update(env or {})
    return base


def _ctx(tmp_path):
    return session_start.orchestrator_context(tmp_path)


def test_claude_output_has_title_and_context(home, tmp_path):
    out = json.loads(session_start.render("claude", {"session_id": "s1"}, {}, tmp_path))
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "SessionStart"
    assert spec["sessionTitle"] == "Orquestador"
    assert spec["additionalContext"] == _ctx(tmp_path)
    assert "Role: agent-orchestrator" in spec["additionalContext"]


def test_codex_output_has_no_title(home, tmp_path):
    out = json.loads(session_start.render("codex", {"session_id": "s1"}, {}, tmp_path))
    assert set(out) == {"hookSpecificOutput"}
    assert set(out["hookSpecificOutput"]) == {"hookEventName", "additionalContext"}


def test_antigravity_inject_steps(home, tmp_path):
    out = json.loads(session_start.render("antigravity", {"conversationId": "c1"}, {}, tmp_path))
    assert out == {"injectSteps": [{"systemMessage": {"systemMessage": _ctx(tmp_path)}}]}


@pytest.mark.parametrize("tool", ["opencode", "pi"])
def test_opencode_pi_json(home, tmp_path, tool):
    out = json.loads(session_start.render(tool, {}, {}, tmp_path))
    assert out == {"context": _ctx(tmp_path), "title": "Orquestador"}


@pytest.mark.parametrize("tool", TOOLS)
def test_worker_env_prints_nothing(home, tmp_path, tool):
    env = {"AGENT_ORCHESTRATOR_ROLE": "worker"}
    assert session_start.render(tool, {"session_id": "s1"}, env, tmp_path) == ""
    proc = run_cli("session-start", "--tool", tool, "--session-id", "s1",
                   stdin=json.dumps({"session_id": "s1"}), env=env)
    assert proc.returncode == 0 and proc.stdout == ""
    assert not (home.state / "sessions").exists()


def test_project_role_file_overrides_template(home, tmp_path):
    repo = make_repo(tmp_path)
    role = repo / ".agents" / "agents"
    role.mkdir(parents=True)
    (role / "agent-orchestrator.md").write_text("# Mi orquestador\n", encoding="utf-8")
    assert session_start.orchestrator_context(repo) == "# Mi orquestador\n"
    sub = repo / "a" / "b"
    sub.mkdir(parents=True)
    assert session_start.orchestrator_context(sub) == "# Mi orquestador\n"


def test_context_capped_at_9000_chars(home, tmp_path):
    repo = make_repo(tmp_path)
    role = repo / ".agents" / "agents"
    role.mkdir(parents=True)
    (role / "agent-orchestrator.md").write_text("x" * 20000, encoding="utf-8")
    text = session_start.orchestrator_context(repo)
    assert len(text) <= 9000
    assert "agent-orchestrator.md" in text.splitlines()[-1]


@pytest.mark.parametrize("stdin,tool", [("", "claude"), ("{", "claude"), ("[]", "codex"),
                                        ('{"session_id": "s"}', "nonexistent")])
def test_bad_stdin_prints_nothing_and_logs(home, stdin, tool):
    proc = run_cli("session-start", "--tool", tool, stdin=stdin, env=_no_worker())
    assert proc.returncode == 0
    assert proc.stdout == ""
    lines = (home.state / "errors.log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and "session-start" in lines[0]


def test_cli_prints_hook_json_not_wrapped(home, tmp_path):
    proc = run_cli("session-start", "--tool", "claude", stdin=json.dumps({"session_id": "s9", "cwd": str(tmp_path)}),
                   env=_no_worker())
    assert proc.returncode == 0
    out = json.loads(proc.stdout)
    assert out["hookSpecificOutput"]["sessionTitle"] == "Orquestador"


@pytest.mark.parametrize("tool,payload,args,sid", [
    ("claude", {"session_id": "abc"}, [], "abc"),
    ("codex", {"session_id": "cx1"}, [], "cx1"),
    ("antigravity", {"conversationId": "conv7"}, [], "conv7"),
    ("opencode", {}, ["--session-id", "oc3"], "oc3"),
    ("pi", {}, ["--session-id", "pi5"], "pi5"),
])
def test_session_recorded(home, tmp_path, tool, payload, args, sid):
    proc = run_cli("session-start", "--tool", tool, *args, stdin=json.dumps(payload), env=_no_worker())
    assert proc.returncode == 0 and proc.stdout.strip()
    rec = json.loads((home.state / "sessions" / ("%s-%s.json" % (tool, sid))).read_text(encoding="utf-8"))
    assert rec["tool"] == tool and rec["session_id"] == sid
    assert rec["cwd"] and rec["started_at"].endswith("Z")


def test_record_start_without_id_and_unsafe_id(home, tmp_path):
    path = sessions.record_start("pi", None, tmp_path)
    assert path.parent == paths.state_home() / "sessions" and path.is_file()
    assert json.loads(path.read_text(encoding="utf-8"))["session_id"] is None
    odd = sessions.record_start("claude", "../../etc/x", tmp_path)
    assert odd.parent == paths.state_home() / "sessions"


# ---- adapters -------------------------------------------------------------------------------

STATUS = "agent-orchestrator: start as Orchestrator"


def _hook_entries(data):
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "command":
                found.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(data)
    return found


def _script_from(command, subst):
    for token in subst:
        command = command.replace(token, "")
    rel = command.split("python3", 1)[1].strip().strip('"').split('" ')[0].split(" session-start")[0].strip().strip('"')
    return rel


@pytest.mark.parametrize("rel,token,tool,matcher", [
    ("hooks/hooks.json", "${CLAUDE_PLUGIN_ROOT}", "claude", None),
    ("hooks/codex-hooks.json", "${PLUGIN_ROOT}", "codex", "startup"),
    ("hooks.json", None, "antigravity", None),
])
def test_json_adapters_valid_and_point_at_script(rel, token, tool, matcher):
    data = json.loads((PLUGIN / rel).read_text(encoding="utf-8"))
    text = json.dumps(data)
    assert "SessionStart" in text
    entries = [e for e in _hook_entries(data) if "session-start" in e["command"]]
    assert len(entries) == 1
    cmd = entries[0]["command"]
    assert cmd.startswith("python3 ") and cmd.endswith("session-start --tool %s" % tool)
    if token:
        assert token in cmd
        assert STATUS == entries[0]["statusMessage"]
        script = cmd.split(token, 1)[1].split('"')[0].lstrip("/")
    else:
        assert "statusMessage" not in entries[0]
        script = cmd.split("python3 ", 1)[1].split(" session-start")[0]
        assert script.startswith("./")
    assert (PLUGIN / script).resolve() == SCRIPT.resolve()
    if matcher:
        assert '"matcher": "%s"' % matcher in json.dumps(data, indent=0).replace('":"', '": "') or matcher in text


def test_manifest_paths_exist():
    codex = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert (PLUGIN / codex["hooks"]).is_file()
    pkg = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
    assert (PLUGIN / pkg["exports"]["."]).is_file()
    for ext in pkg["pi"]["extensions"]:
        assert (PLUGIN / ext).is_file()


@pytest.mark.parametrize("rel", ["opencode/agent-orchestrator.js", "pi/extensions/agent-orchestrator.ts"])
def test_js_ts_adapters_static(rel):
    text = (PLUGIN / rel).read_text(encoding="utf-8")
    assert "AGENT_ORCHESTRATOR_ROLE" in text and '"worker"' in text
    assert "session-start" in text and "execFileSync" in text
    assert "import.meta.url" in text
    assert "shell: true" not in text and "execSync(" not in text
    assert text.index("AGENT_ORCHESTRATOR_ROLE") < text.index("session-start")


def _node_ok():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    res = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30)
    try:
        major, minor = [int(x) for x in res.stdout.strip().lstrip("v").split(".")[:2]]
    except ValueError:
        pytest.skip("cannot read the node version")
    if (major, minor) < (22, 18):
        pytest.skip("node >= 22.18 (native .ts support) is required")
    return node


def test_opencode_adapter_runs_with_fake_ctx(home, tmp_path):
    node = _node_ok()
    script = """
const mod = await import(process.argv[1]);
const hooks = {}; const updates = [];
const ctx = { session: { hook: async (n, f) => { hooks[n] = f; }, update: async (u) => { updates.push(u); } },
              tool: { hook: async () => {} } };
await mod.default.setup(ctx);
const event = { sessionID: 'oc-1', system: [] };
if (hooks.context) { await hooks.context(event); await hooks.context(event); }
console.log(JSON.stringify({ hooks: Object.keys(hooks), system: event.system.length, updates, text: event.system[0] && event.system[0].text.slice(0, 20) }));
"""
    env = _no_worker({"HOME": str(home.home), "AGENT_ORCHESTRATOR_HOME": str(home.state)})
    res = subprocess.run([node, "--input-type=module", "-e", script, (PLUGIN / "opencode" / "agent-orchestrator.js").as_uri()],
                         capture_output=True, text=True, timeout=60, env=env, cwd=str(tmp_path))
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["system"] == 2 and "context" in out["hooks"]
    assert out["updates"] == [{"sessionID": "oc-1", "title": "Orquestador"}]
    assert out["text"].startswith("# Role: agent-orch")
    assert (home.state / "sessions" / "opencode-oc-1.json").is_file()
    env["AGENT_ORCHESTRATOR_ROLE"] = "worker"
    res = subprocess.run([node, "--input-type=module", "-e", script, (PLUGIN / "opencode" / "agent-orchestrator.js").as_uri()],
                         capture_output=True, text=True, timeout=60, env=env, cwd=str(tmp_path))
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["system"] == 0 and out["updates"] == [] and "context" not in out["hooks"]


# ---- review fixes -----------------------------------------------------------------------------

def test_context_printed_even_if_session_record_fails(home, tmp_path):
    (home.state / "sessions").mkdir()
    os.chmod(str(home.state / "sessions"), 0o555)
    try:
        proc = run_cli("session-start", "--tool", "claude", stdin=json.dumps({"session_id": "s1"}),
                       env=_no_worker())
    finally:
        os.chmod(str(home.state / "sessions"), 0o755)
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["hookSpecificOutput"]["sessionTitle"] == "Orquestador"
    assert "session-start" in (home.state / "errors.log").read_text(encoding="utf-8")


def test_unreadable_role_file_falls_back_to_template(home, tmp_path):
    repo = make_repo(tmp_path)
    role = repo / ".agents" / "agents"
    role.mkdir(parents=True)
    (role / "agent-orchestrator.md").write_bytes(b"\xff\xfe\x00bad")
    text = session_start.orchestrator_context(repo)
    assert "Role: agent-orchestrator" in text
    assert "UnicodeDecodeError" in (home.state / "errors.log").read_text(encoding="utf-8")


def test_antigravity_uses_payload_cwd_for_project_role(home, tmp_path):
    repo = make_repo(tmp_path)
    role = repo / ".agents" / "agents"
    role.mkdir(parents=True)
    (role / "agent-orchestrator.md").write_text("# Del proyecto\n", encoding="utf-8")
    proc = run_cli("session-start", "--tool", "antigravity",
                   stdin=json.dumps({"conversationId": "c1", "cwd": str(repo)}), env=_no_worker())
    out = json.loads(proc.stdout)
    assert out["injectSteps"][0]["systemMessage"]["systemMessage"] == "# Del proyecto\n"


def test_pi_passes_session_id_and_injects_once():
    text = (PLUGIN / "pi" / "extensions" / "agent-orchestrator.ts").read_text(encoding="utf-8")
    assert "getSessionId" in text and "--session-id" in text
    assert "injected" in text


def test_packaging_pi_session_id_documented():
    assert "getSessionId()" in (PLUGIN / "PACKAGING.md").read_text(encoding="utf-8")
