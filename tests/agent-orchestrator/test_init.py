from __future__ import annotations

import ao_helpers  # noqa: F401  (sets sys.path)
from ao_helpers import cli_json, make_repo


def _templates(tmp_path):
    root = tmp_path / "templates"
    (root / "agents").mkdir(parents=True)
    (root / "workflows").mkdir()
    (root / "agents" / "agent-code-worker.md").write_text("worker\n", encoding="utf-8")
    (root / "workflows" / "agent-flow-issue.md").write_text("flow\n", encoding="utf-8")
    (root / "workflows" / "notes.txt").write_text("ignored\n", encoding="utf-8")
    return root


def test_init_creates_then_keeps(home, tmp_path):
    from agent_orchestrator_lib import init_project

    repo = make_repo(tmp_path)
    root = _templates(tmp_path)
    first = init_project.init(repo, root)
    agent = repo / ".agents" / "agents" / "agent-code-worker.md"
    flow = repo / ".agents" / "workflows" / "agent-flow-issue.md"
    assert sorted(first.created) == sorted([agent, flow])
    assert first.kept == []
    assert not (repo / ".agents" / "workflows" / "notes.txt").exists()
    agent.write_text("edited\n", encoding="utf-8")
    second = init_project.init(repo, root)
    assert second.created == []
    assert sorted(second.kept) == sorted([agent, flow])
    assert agent.read_text(encoding="utf-8") == "edited\n"


def test_init_works_with_spaces_and_accents(home, tmp_path):
    from agent_orchestrator_lib import init_project

    repo = make_repo(tmp_path, "mi repo ñ")
    result = init_project.init(repo, _templates(tmp_path))
    assert len(result.created) == 2


def test_init_missing_templates_is_empty(home, tmp_path):
    from agent_orchestrator_lib import init_project

    repo = make_repo(tmp_path)
    result = init_project.init(repo, tmp_path / "nope")
    assert result.created == [] and result.kept == []


def test_cli_init_json(home, tmp_path):
    from ao_helpers import run_cli

    repo = make_repo(tmp_path)
    data = cli_json(run_cli("init", "--repo", str(repo)))
    assert data["ok"] is True
    assert isinstance(data["created"], list) and isinstance(data["kept"], list)


def test_init_never_writes_through_a_symlink(home, tmp_path):
    from agent_orchestrator_lib import init_project

    repo = make_repo(tmp_path)
    target = tmp_path / "outside.txt"
    link = repo / ".agents" / "agents" / "agent-code-worker.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(target)  # dangling symlink
    result = init_project.init(repo, _templates(tmp_path))
    assert link in result.kept
    assert not target.exists()
