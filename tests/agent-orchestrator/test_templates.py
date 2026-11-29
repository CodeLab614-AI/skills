from __future__ import annotations

import re

import pytest

import ao_helpers  # noqa: F401
from ao_helpers import ROOT

SKILL = ROOT / "plugins" / "agent-orchestrator" / "skills" / "agent-orchestrator"
TEMPLATES = SKILL / "templates"

AGENTS = [
    "agent-orchestrator", "agent-code-worker", "agent-code-reviewer",
    "agent-unit-test-worker", "agent-unit-test-reviewer",
    "agent-e2e-worker", "agent-e2e-reviewer",
    "agent-docs-worker", "agent-docs-reviewer",
]
WORKFLOWS = ["agent-flow-quick", "agent-flow-full"]
REVIEWERS = [a for a in AGENTS if a.endswith("-reviewer")]
WORKERS = [a for a in AGENTS if a.endswith("-worker")]


def _files():
    return (
        [TEMPLATES / "agents" / (a + ".md") for a in AGENTS]
        + [TEMPLATES / "workflows" / (w + ".md") for w in WORKFLOWS]
    )


def _text(path):
    return path.read_text(encoding="utf-8")


def test_all_templates_exist():
    for path in _files():
        assert path.is_file(), path


def test_skill_md_exists_with_frontmatter():
    text = _text(SKILL / "SKILL.md")
    assert text.startswith("---\nname: agent-orchestrator\n")
    assert "description:" in text.split("---")[1]
    assert "agent-orchestrator.md" in text


def test_orchestrator_prompt_size_and_markers():
    text = _text(TEMPLATES / "agents" / "agent-orchestrator.md")
    assert len(text) <= 9000
    for marker in ("gh issue create --parent", "task-start", "launch", "task-merge",
                   "metrics", "Closes #", "listo para integrar"):
        assert marker in text, marker


def test_orchestrator_order_issue_rules():
    text = _text(TEMPLATES / "agents" / "agent-orchestrator.md")
    positions = [text.index(m) for m in
                 ("gh issue develop", "task-start", "task-merge", "listo para integrar")]
    assert positions == sorted(positions)


@pytest.mark.parametrize("name", REVIEWERS)
def test_reviewers_report_format(name):
    text = _text(TEMPLATES / "agents" / (name + ".md"))
    assert "PASA" in text and "NO PASA" in text
    assert "no verificado" in text
    assert re.search(r"archivo:l[ií]nea", text)


@pytest.mark.parametrize("name", WORKERS)
def test_workers_rules(name):
    text = _text(TEMPLATES / "agents" / (name + ".md"))
    assert "failing" in text and "passing" in text
    assert "Git write" in text
    assert ".gitignore" in text
    assert "shared files" in text


def test_no_ai_attribution():
    for path in _files() + [SKILL / "SKILL.md"]:
        text = _text(path)
        assert "Co-Authored-By" not in text, path
        assert "Generated with" not in text, path


def test_workflows_have_step_table():
    for w in WORKFLOWS:
        text = _text(TEMPLATES / "workflows" / (w + ".md"))
        assert "| Step | Role | Tool | Model | Effort |" in text


def test_guardrails_pass_on_new_markdown():
    import sys
    sys.path.insert(0, str(ROOT / "tests" / "security"))
    from guardrails import find_instruction_violations
    assert find_instruction_violations(ROOT) == []


def _orch():
    return _text(TEMPLATES / "agents" / "agent-orchestrator.md")


@pytest.mark.parametrize("name", REVIEWERS)
def test_reviewers_do_not_check_worker_report(name):
    text = _text(TEMPLATES / "agents" / (name + ".md"))
    assert "failing line" not in text and "tests written first" not in text
    assert "/tmp" in text
    assert "never edit the worker's worktree" in text.lower()


@pytest.mark.parametrize("name", REVIEWERS + WORKERS)
def test_language_line(name):
    text = _text(TEMPLATES / "agents" / (name + ".md"))
    assert "in the language given in the `Language:` line of your task prompt" in text


def test_orchestrator_checks_red_line_before_review():
    text = _orch()
    assert "Language: <" in text
    assert "before passing the change to the reviewer" in text.lower()
    assert "red and green" in text


def test_orchestrator_diff_recipe_and_role_example():
    text = _orch()
    assert "git -C <worktree> add -N ." in text
    assert "git -C <worktree> diff" in text
    assert "--role agent-code-worker" in text


def test_issue_window_start_before_first_task():
    text = _orch()
    assert text.index("issue-window start") < text.index("task-start")
    for w in WORKFLOWS:
        assert "issue-window start" in _text(TEMPLATES / "workflows" / (w + ".md"))


def test_workflow_wording():
    assert "one worker plus its reviewer" in _text(TEMPLATES / "workflows" / "agent-flow-quick.md")
    full = _text(TEMPLATES / "workflows" / "agent-flow-full.md")
    assert "own sub-issues" in full and "after the code sub-issues are merged" in full


def test_orchestrator_posts_live_metrics_after_each_merge():
    text = _orch()
    assert "issue-window done" in text and "metrics --issue N --post" in text
    assert text.index("task-merge --issue") < text.index("issue-window done")


ISOLATION = ("HOME=<tmp dir>", "GIT_CONFIG_GLOBAL=<tmp>/gitconfig", "GIT_CONFIG_NOSYSTEM=1")


@pytest.mark.parametrize("name", REVIEWERS + WORKERS)
def test_git_config_isolation_rule(name):
    text = _text(TEMPLATES / "agents" / (name + ".md"))
    for token in ISOLATION:
        assert token in text, token
    assert "--global" in text and "--system" in text
    assert "local bare origin" in text


def test_orchestrator_isolation_line_and_language_line():
    text = _orch()
    assert len(text) <= 9000
    for token in ISOLATION:
        assert token in text, token
    assert "`T<task> <role>: <short text>`" in text
    assert "Language: <the person's language>" in text
