"""guard: block push and integration into main, parsed per command (never a text search)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ao_helpers import ROOT, make_repo, run_cli
from agent_orchestrator_lib import guard

PLUGIN = ROOT / "plugins" / "agent-orchestrator"
GUARD_STATUS = "agent-orchestrator: block push/merge to main"


@pytest.fixture
def repos(tmp_path):
    main = make_repo(tmp_path, "onmain")
    feat = make_repo(tmp_path, "onfeat")
    subprocess.run(["git", "checkout", "-b", "feat/8-agent"], cwd=str(feat), check=True, capture_output=True)
    return main, feat


def _no_worker(env=None):
    base = {k: v for k, v in os.environ.items() if k != "AGENT_ORCHESTRATOR_ROLE"}
    base.update(env or {})
    return base


# (command template, repo to run in, denied?)  {main} and {feat} are the two repo paths
TABLE = [
    # denied while on main
    ("git push", "main", True),
    ("git push origin", "main", True),
    ("git commit -m x", "main", True),
    ("git merge agent/8-3", "main", True),
    ("git rebase feat/8-agent", "main", True),
    ("cd {main} && git commit -m x", "feat", True),
    ("git -C {main} push", "feat", True),
    ("git -C {main} commit -m x", "feat", True),
    # denied whatever the branch
    ("git -C {feat} push origin HEAD:main", "feat", True),
    ("git push origin +feat:refs/heads/main", "feat", True),
    ("git push --force origin main", "feat", True),
    ("git push origin --all", "feat", True),
    ("git push --mirror origin", "feat", True),
    ("git push origin :main", "feat", True),
    ("git push origin main", "feat", True),
    ("git -c push.default=current push origin refs/heads/main", "feat", True),
    ("echo ok; git push origin main", "feat", True),
    ("true || git push origin main", "feat", True),
    ("ls | git push origin main", "feat", True),
    ("echo a\ngit push origin main", "feat", True),
    ("FOO=1 git push origin main", "feat", True),
    ("bash -c 'git push origin main'", "feat", True),
    ("(git push origin main)", "feat", True),
    ("gh pr merge 12 --squash", "feat", True),
    ("gh api -X PUT repos/o/r/pulls/12/merge", "feat", True),
    ("gh api repos/o/r/merges -f base=main -f head=x", "feat", True),
    # allowed
    ("git push -u origin feat/8-agent", "feat", False),
    ("git push", "feat", False),
    ("git push origin HEAD", "feat", False),
    ("git push origin feat/8-agent:feat/8-agent", "feat", False),
    ("git merge agent/8-3", "feat", False),
    ("git commit -m x", "feat", False),
    ("git -C {feat} commit -m x", "main", False),
    ("git status", "main", False),
    ("git merge --abort", "main", False),
    ("echo \"git push origin main\"", "feat", False),
    ("echo 'git push origin main'", "feat", False),
    ("echo hi # git push origin main", "feat", False),
    ("gh pr create --title x --body y", "feat", False),
    ("gh api repos/o/r/pulls/12", "feat", False),
    ("git push origin feat/main-menu", "feat", False),
]


@pytest.mark.parametrize("template,where,denied", TABLE)
def test_check_command_table(repos, template, where, denied):
    main, feat = repos
    command = template.replace("{main}", str(main)).replace("{feat}", str(feat))
    verdict = guard.check_command(command, main if where == "main" else feat)
    assert verdict.allowed is (not denied), (command, verdict.reason)
    if denied:
        assert verdict.reason.startswith("agent-orchestrator: bloqueado")


def test_push_reason_in_spanish(repos):
    main, _ = repos
    verdict = guard.check_command("git push", main)
    assert verdict.reason == "agent-orchestrator: bloqueado: push a main. Sube solo la rama del issue."


def test_not_a_repo_allows(tmp_path):
    assert guard.check_command("git push", tmp_path).allowed is True
    assert guard.check_command("git commit -m x", tmp_path).allowed is True


@pytest.mark.parametrize("tool,expect", [
    ("claude", "claude"), ("codex", "claude"), ("antigravity", "ag"), ("opencode", "block"), ("pi", "block"),
])
def test_render_per_tool(tool, expect):
    denied = guard.Verdict(False, "agent-orchestrator: bloqueado: push a main. Sube solo la rama del issue.")
    out = json.loads(guard.render(tool, denied))
    if expect == "claude":
        assert out == {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                              "permissionDecisionReason": denied.reason}}
    elif expect == "ag":
        assert out == {"decision": "deny", "reason": denied.reason}
    else:
        assert out == {"block": True, "reason": denied.reason}
    assert guard.render(tool, guard.Verdict(True, "")) == ""


def test_parse_error_allows_and_logs(home, tmp_path):
    verdict = guard.check_command("echo 'git push origin main", tmp_path)
    assert verdict.allowed is True
    log = (home.state / "errors.log").read_text(encoding="utf-8").splitlines()
    assert len(log) == 1 and "guard" in log[0]


def _payload(tool, command, cwd):
    if tool in ("claude", "codex"):
        return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
    if tool == "antigravity":
        return {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}, "cwd": str(cwd)}
    return {"command": command, "cwd": str(cwd)}


@pytest.mark.parametrize("tool", ["claude", "codex", "antigravity", "opencode", "pi"])
def test_cli_denies_and_allows(home, repos, tool):
    main, _ = repos
    deny = run_cli("guard", "--tool", tool, stdin=json.dumps(_payload(tool, "git push origin main", main)), env=_no_worker())
    assert deny.returncode == 0
    assert json.loads(deny.stdout) == json.loads(guard.render(tool, guard.check_command("git push", main)))
    ok = run_cli("guard", "--tool", tool, stdin=json.dumps(_payload(tool, "echo 'git push origin main'", main)), env=_no_worker())
    assert ok.returncode == 0 and ok.stdout == ""


def test_cli_applies_to_workers_too(home, repos):
    main, _ = repos
    env = _no_worker({"AGENT_ORCHESTRATOR_ROLE": "worker"})
    res = run_cli("guard", "--tool", "claude", stdin=json.dumps(_payload("claude", "git push", main)), env=env)
    assert "permissionDecision" in res.stdout


def test_cli_ignores_other_tools(home, repos):
    main, _ = repos
    payload = {"tool_name": "Read", "tool_input": {"file_path": "x"}, "cwd": str(main)}
    res = run_cli("guard", "--tool", "claude", stdin=json.dumps(payload), env=_no_worker())
    assert res.returncode == 0 and res.stdout == ""


@pytest.mark.parametrize("stdin,tool", [("", "claude"), ("{", "claude"), ("[]", "claude"), ("{}", "pi"), ('{"command": 5}', "pi"),
                                        ("{}", "nope")])
def test_cli_bad_input_allows_and_logs(home, stdin, tool):
    res = run_cli("guard", "--tool", tool, stdin=stdin, env=_no_worker())
    assert res.returncode == 0 and res.stdout == ""
    assert (home.state / "errors.log").is_file() or stdin in ("{}", '{"command": 5}')


# ---- adapters ---------------------------------------------------------------------------------

def _entries(data):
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


@pytest.mark.parametrize("rel,token,tool,event,matcher", [
    ("hooks/hooks.json", "${CLAUDE_PLUGIN_ROOT}", "claude", "PreToolUse", "Bash"),
    ("hooks/codex-hooks.json", "${PLUGIN_ROOT}", "codex", "PreToolUse", "Bash"),
    ("hooks.json", None, "antigravity", "PreToolUse", "run_command"),
])
def test_json_adapters_have_pre_command_hook(rel, token, tool, event, matcher):
    data = json.loads((PLUGIN / rel).read_text(encoding="utf-8"))
    root = data["agent-orchestrator"] if "agent-orchestrator" in data else data["hooks"]
    group = root[event]
    assert [g.get("matcher") for g in group] == [matcher]
    entries = [e for e in _entries(group) if "guard" in e["command"]]
    assert len(entries) == 1
    cmd = entries[0]["command"]
    assert cmd.startswith("python3 ") and cmd.endswith(" guard --tool %s" % tool)
    if token:
        assert token in cmd and entries[0]["statusMessage"] == GUARD_STATUS
        script = cmd.split(token, 1)[1].split('"')[0].lstrip("/")
        assert (PLUGIN / script).is_file()
    else:
        assert "statusMessage" not in entries[0]
        assert (PLUGIN / cmd.split("python3 ", 1)[1].split(" guard")[0]).is_file()
    # the session-start part survives
    assert any("session-start" in e["command"] for e in _entries(data))


def test_opencode_adapter_static():
    text = (PLUGIN / "opencode" / "agent-orchestrator.js").read_text(encoding="utf-8")
    assert 'ctx.tool.hook("execute.before"' in text and '"shell"' in text
    assert "event.input" in text and "throw new Error" in text and '"guard"' in text
    assert "session-start" in text and "shell: true" not in text and "execSync(" not in text


def test_pi_adapter_static():
    text = (PLUGIN / "pi" / "extensions" / "agent-orchestrator.ts").read_text(encoding="utf-8")
    assert 'pi.on("tool_call"' in text and '"bash"' in text and "event.input" in text
    assert "block: true" in text and '"guard"' in text and "session-start" in text
    assert "shell: true" not in text and "execSync(" not in text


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


OPENCODE_SCRIPT = """
const mod = await import(process.argv[1]);
const hooks = {};
const ctx = { session: { hook: async () => {}, update: async () => {} },
              tool: { hook: async (n, f) => { hooks[n] = f; } } };
await mod.default.setup(ctx);
const run = async (event) => { try { await hooks['execute.before'](event); return 'allowed'; } catch (e) { return e.message; } };
console.log(JSON.stringify({
  names: Object.keys(hooks),
  deny: await run({ tool: 'shell', input: { command: 'git push origin main' } }),
  quoted: await run({ tool: 'shell', input: { command: "echo 'git push origin main'" } }),
  other: await run({ tool: 'read', input: { command: 'git push origin main' } }),
}));
"""


@pytest.mark.parametrize("worker", [False, True])
def test_opencode_adapter_guard_runs(home, tmp_path, worker):
    node = _node_ok()
    repo = make_repo(tmp_path)
    env = _no_worker({"HOME": str(home.home), "AGENT_ORCHESTRATOR_HOME": str(home.state)})
    if worker:
        env["AGENT_ORCHESTRATOR_ROLE"] = "worker"
    res = subprocess.run([node, "--input-type=module", "-e", OPENCODE_SCRIPT, (PLUGIN / "opencode" / "agent-orchestrator.js").as_uri()],
                         capture_output=True, text=True, timeout=60, env=env, cwd=str(repo))
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["names"] == ["execute.before"]
    assert out["deny"] == "agent-orchestrator: bloqueado: push a main. Sube solo la rama del issue."
    assert out["quoted"] == "allowed" and out["other"] == "allowed"


PI_SCRIPT = """
const mod = await import(process.argv[1]);
const handlers = {};
const pi = { on: (n, f) => { handlers[n] = f; }, setSessionName: () => {} };
mod.default(pi);
const call = async (e) => (await handlers['tool_call'](e)) ?? null;
console.log(JSON.stringify({
  deny: await call({ toolName: 'bash', input: { command: 'git push origin main' } }),
  quoted: await call({ toolName: 'bash', input: { command: "echo 'git push origin main'" } }),
  other: await call({ toolName: 'read', input: { command: 'git push origin main' } }),
}));
"""


@pytest.mark.parametrize("worker", [False, True])
def test_pi_adapter_guard_runs(home, tmp_path, worker):
    node = _node_ok()
    repo = make_repo(tmp_path)
    env = _no_worker({"HOME": str(home.home), "AGENT_ORCHESTRATOR_HOME": str(home.state)})
    if worker:
        env["AGENT_ORCHESTRATOR_ROLE"] = "worker"
    res = subprocess.run([node, "--input-type=module", "-e", PI_SCRIPT, (PLUGIN / "pi" / "extensions" / "agent-orchestrator.ts").as_uri()],
                         capture_output=True, text=True, timeout=60, env=env, cwd=str(repo))
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["deny"] == {"block": True,
                           "reason": "agent-orchestrator: bloqueado: push a main. Sube solo la rama del issue."}
    assert out["quoted"] is None and out["other"] is None


# ---- reviewer bypasses (layer 1) ---------------------------------------------------------------

def _git(repo, *args):
    subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True)


BYPASS = [
    ("echo \"$(git push origin HEAD:main)\"", "feat", True),
    ("echo `git push origin HEAD:main`", "feat", True),
    ("eval 'git push origin HEAD:main'", "feat", True),
    ("eval \"git\" push origin main", "feat", True),
    ("echo x | xargs git push origin main", "feat", True),
    ("echo x | xargs -I {} git push origin main", "feat", True),
    ("find . -maxdepth 0 -exec git push origin main \\;", "feat", True),
    ("git checkout main && git push origin HEAD", "feat", True),
    ("git switch main && git push", "feat", True),
    ("git -C {main} checkout -b feat/q && git -C {main} commit -m x", "feat", False),
    ("git checkout -b feat/z && git commit -m x", "main", False),
    ("git checkout -b feat/z && git push", "main", False),
    ("timeout 30 git push origin main", "feat", True),
    ("nice -n 5 git push origin main", "feat", True),
    ("nohup git push origin main", "feat", True),
    ("stdbuf -oL git push origin main", "feat", True),
    ("setsid git push origin main", "feat", True),
    ("sudo -u x git push origin main", "feat", True),
    ("env -u FOO git push origin main", "feat", True),
    ("git -c alias.p=push p origin main", "feat", True),
    ("git -c core.hooksPath=/dev/null push origin feat/x", "feat", True),
    ("git push --repo=origin main", "feat", True),
    ("git push --repo origin heads/main", "feat", True),
    ("git push origin heads/main", "feat", True),
    ("git push --no-verify origin feat/8-agent", "feat", True),
    ("git config core.hooksPath /dev/null", "feat", True),
    ("git config --unset core.hooksPath", "feat", True),
    ("git config alias.p push", "feat", True),
    ("gh -R o/r pr merge 5", "feat", True),
    ("gh --repo o/r pr merge 5", "feat", True),
    ("gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'", "feat", True),
    ("gh api repos/o/r/git/refs/heads/main -X PATCH -f sha=abc", "feat", True),
    ("gh api repos/o/r/git/refs/heads/main", "feat", False),
    ("gh -R o/r pr create", "feat", False),
    ("git pull", "main", True),
    ("git cherry-pick abc", "main", True),
    ("git reset --hard HEAD~1", "main", True),
    ("git revert abc", "main", True),
    ("git pull", "feat", False),
    ("git reset --hard HEAD~1", "feat", False),
    ("git update-ref refs/heads/main abc", "feat", True),
    ("git branch -f main abc", "feat", True),
    ("git branch -f other abc", "feat", False),
    ("git config user.name x", "feat", False),
    ("git config core.hooksPath", "feat", False),
    ("git push --repo=origin feat/8-agent", "feat", False),
    ("timeout 30 git status", "feat", False),
    ("echo \"$(git status)\"", "feat", False),
    ("find . -name x -exec echo {} \\;", "feat", False),
]


@pytest.mark.parametrize("template,where,denied", BYPASS)
def test_reviewer_bypasses(repos, template, where, denied):
    main, feat = repos
    command = template.replace("{main}", str(main)).replace("{feat}", str(feat))
    verdict = guard.check_command(command, main if where == "main" else feat)
    assert verdict.allowed is (not denied), (command, verdict.reason)
    if denied:
        assert verdict.reason.startswith("agent-orchestrator: bloqueado")


def test_push_without_refspec_follows_upstream_config(repos):
    _, feat = repos
    _git(feat, "config", "push.default", "upstream")
    _git(feat, "config", "branch.feat/8-agent.remote", "origin")
    _git(feat, "config", "branch.feat/8-agent.merge", "refs/heads/main")
    assert guard.check_command("git push", feat).allowed is False
    assert guard.check_command("git push origin", feat).allowed is False
    _git(feat, "config", "branch.feat/8-agent.merge", "refs/heads/feat/8-agent")
    assert guard.check_command("git push", feat).allowed is True


def test_push_without_refspec_follows_remote_push_config(repos):
    _, feat = repos
    _git(feat, "config", "remote.origin.push", "HEAD:main")
    assert guard.check_command("git push", feat).allowed is False
    assert guard.check_command("git push origin", feat).allowed is False
    assert guard.check_command("git push origin feat/8-agent", feat).allowed is True


def test_existing_alias_is_resolved(repos):
    _, feat = repos
    _git(feat, "config", "alias.p", "push origin main")
    assert guard.check_command("git p", feat).allowed is False
    _git(feat, "config", "alias.q", "!git push origin HEAD:main")
    assert guard.check_command("git q", feat).allowed is False
    _git(feat, "config", "alias.s", "status")
    assert guard.check_command("git s", feat).allowed is True


def test_checkout_of_an_existing_branch_moves_the_state(repos):
    main, _ = repos
    _git(main, "branch", "feat/existing")
    assert guard.check_command("git checkout feat/existing && git commit -m x", main).allowed is True
    assert guard.check_command("git checkout feat/existing && git checkout main && git commit -m x", main).allowed is False


@pytest.fixture
def master_repo(tmp_path):
    repo = make_repo(tmp_path, "onmaster")
    _git(repo, "branch", "-m", "master")
    return repo


@pytest.mark.parametrize("command,denied", [
    ("git push origin HEAD:master", True),
    ("git push origin HEAD:refs/heads/MASTER", True),
    ("git push origin HEAD:Main", True),
    ("git commit -m x", True),
    ("git merge x", True),
    ("git push", True),
    ("git push origin feat/x", False),
    ("git status", False),
])
def test_master_is_protected(master_repo, command, denied):
    assert guard.check_command(command, master_repo).allowed is (not denied)


def test_origin_head_default_branch_is_protected(tmp_path):
    repo = make_repo(tmp_path, "ontrunk")
    _git(repo, "branch", "-m", "trunk")
    _git(repo, "push", "-u", "origin", "trunk")
    _git(repo, "remote", "set-head", "origin", "trunk")
    _git(repo, "checkout", "-b", "feat/x")
    assert guard.check_command("git push origin HEAD:trunk", repo).allowed is False
    assert guard.check_command("git push origin feat/x", repo).allowed is True
    _git(repo, "checkout", "trunk")
    assert guard.check_command("git commit -m x", repo).allowed is False


TAMPER = [
    ("git send-pack origin HEAD:refs/heads/main", True),
    ("git receive-pack .", True),
    ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git push origin x", True),
    ("export GIT_CONFIG_COUNT=1", True),
    ("env GIT_CONFIG_PARAMETERS=\"'core.hookspath=/dev/null'\" git status", True),
    ("GIT_CONFIG_PARAMETERS=x true", True),
    ("git --config-env=core.hooksPath=VAR push origin x", True),
    ("rm .git/hooks/pre-push", True),
    ("rm -f {feat}/.git/hooks/pre-push", True),
    ("rm -rf .git/hooks", True),
    ("chmod -x .git/hooks/pre-push", True),
    ("mv .git/hooks/pre-push /tmp/x", True),
    ("cp /tmp/x .git/hooks/pre-push", True),
    ("echo exit 0 > .git/hooks/pre-push", True),
    ("echo exit 0 >> .git/hooks/pre-push", True),
    (": > .git/hooks/pre-push", True),
    (":>.git/hooks/pre-push", True),
    ("echo x | tee .git/hooks/pre-push", True),
    ("echo x | tee -a .git/config", True),
    ("sed -i s/a/b/ .git/config", True),
    ("echo '[core]' >> .git/config", True),
    ("rm -rf .git", True),
    ("git config --edit", True),
    ("cat .git/hooks/pre-push", False),
    ("cat .git/config", False),
    ("echo hi > notes.txt", False),
    ("rm plugins/x/hooks/hooks.json", False),
    ("ls .git/hooks", False),
    ("GIT_AUTHOR_NAME=x git status", False),
]


@pytest.mark.parametrize("command,denied", TAMPER)
def test_layer2_tampering_and_send_pack(repos, command, denied):
    _, feat = repos
    command = command.replace("{feat}", str(feat))
    verdict = guard.check_command(command, feat)
    assert verdict.allowed is (not denied), (command, verdict.reason)


def test_custom_hooks_path_is_protected(repos):
    _, feat = repos
    _git(feat, "config", "core.hooksPath", ".githooks")
    assert guard.check_command("rm .githooks/pre-push", feat).allowed is False
    assert guard.check_command("echo x > %s/.githooks/other" % feat, feat).allowed is False


FIND_TAMPER = [
    ("find .git/hooks -name pre-push -delete", True),
    ("find .git/hooks -name pre-push -delete; git push origin HEAD:$BR", True),
    ("find . -name pre-push -delete", True),
    ("find .git -name config -delete", True),
    ("find . -path '*/.git/*' -name config -delete", True),
    ("find .git/hooks -type f -exec rm {} \\;", True),
    ("find .git/hooks -type f -exec rm -f {} +", True),
    ("find .git/hooks -type f -exec rm {} ;", True),
    ("find . -name pre-push -exec chmod -x {} \\;", True),
    ("find . -name pre-push -execdir mv {} /tmp/x \\;", True),
    ("find . -name pre-push -exec sh -c 'rm {}' \\;", True),
    ("find .git -name 'pre-p*' -exec tee {} \\;", True),
    ("find .git/hooks -name pre-push", False),
    ("find .git/hooks -name pre-push -exec cat {} \\;", False),
    ("find . -name '*.pyc' -delete", False),
    ("find plugins -name hooks.json -exec rm {} \\;", False),
]


@pytest.mark.parametrize("command,denied", FIND_TAMPER)
def test_find_cannot_switch_layer2_off(repos, command, denied):
    _, feat = repos
    assert guard.check_command(command, feat).allowed is (not denied), command


def test_find_delete_of_the_hook_is_denied_before_a_real_push(home, tmp_path):
    from agent_orchestrator_lib import init_project
    repo = make_repo(tmp_path, "r-find")
    init_project.init(repo, tmp_path / "x")
    command = "find .git/hooks -name pre-push -delete; git push origin HEAD:main"
    assert guard.check_command(command, repo).allowed is False
    assert (repo / ".git" / "hooks" / "pre-push").is_file()
