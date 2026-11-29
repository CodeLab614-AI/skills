"""Docs, README and CI for agent-orchestrator (task T11)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
GUIDE_PATH = ROOT / "docs" / "agent-orchestrator.md"
CI = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")

INSTALL_COMMANDS = [
    "claude plugin marketplace add CodeLab614-AI/skills",
    "claude plugin install agent-orchestrator@codelab614-skills",
    "codex plugin marketplace add CodeLab614-AI/skills",
    "codex plugin add agent-orchestrator@codelab614-skills",
    "git clone https://github.com/CodeLab614-AI/skills ~/.agent-orchestrator/src",
    "~/.config/opencode/plugins/agent-orchestrator.js",
    "pi install ~/.agent-orchestrator/src/plugins/agent-orchestrator",
    "agy plugin install ~/.agent-orchestrator/src/plugins/agent-orchestrator",
    "git -C ~/.agent-orchestrator/src pull",
]
UNINSTALL_COMMANDS = [
    "claude plugin uninstall agent-orchestrator@codelab614-skills",
    "claude plugin marketplace remove codelab614-skills",
    "codex plugin remove agent-orchestrator@codelab614-skills",
    "codex plugin marketplace remove codelab614-skills",
    "pi remove ~/.agent-orchestrator/src/plugins/agent-orchestrator",
    "agy plugin uninstall agent-orchestrator",
    "pre-push.agent-orchestrator-chained",
]


def _guide() -> str:
    assert GUIDE_PATH.is_file(), "docs/agent-orchestrator.md does not exist"
    return GUIDE_PATH.read_text(encoding="utf-8")


def _sections():
    en, es = README.split('<a id="espanol"></a>')
    return en, es


def test_readme_mentions_plugin_in_both_languages():
    en, es = _sections()
    assert "agent-orchestrator" in en
    assert "agent-orchestrator" in es
    assert "docs/agent-orchestrator.md" in en
    assert "docs/agent-orchestrator.md" in es


def test_readme_says_skills_sh_does_not_activate_it():
    en, es = _sections()
    assert "**not** through skills.sh" in en
    assert "**no** por skills.sh" in es
    assert "claude plugin install agent-orchestrator@codelab614-skills" in en
    assert "claude plugin install agent-orchestrator@codelab614-skills" in es
    assert "no activa" in es or "no puede activar" in es


def test_readme_keeps_existing_skills():
    for name in ("explain-changes", "teach-me"):
        assert README.count(f"`{name}`") >= 2


def test_guide_lists_the_five_tools():
    guide = _guide()
    for tool in ("Claude Code", "Codex", "OpenCode", "pi", "Antigravity"):
        assert tool in guide, tool


def test_guide_has_install_and_uninstall_commands():
    guide = _guide()
    for cmd in INSTALL_COMMANDS + UNINSTALL_COMMANDS:
        assert cmd in guide, cmd


def test_guide_records_verified_github_installations():
    guide = _guide()
    assert "2026-11-29" in guide
    assert "desde la rama de aceptación en GitHub" in guide
    assert "pendiente de verificar en la aceptación, T12" not in guide
    assert "Hooks need review" in guide
    assert "agent-orchestrator:" in guide


def test_guide_covers_required_topics():
    guide = _guide().lower()
    for word in ("requisitos", "métricas", "flujo", "pre-push", "nunca fusiona",
                 "no verificado", "calculado", "gh issue", "symlink"):
        assert word in guide, word


def test_guide_never_suggests_skills_sh_for_the_plugin():
    guide = _guide()
    assert "skills.sh" in guide  # it must explain why NOT
    assert "npx skills" not in guide
    assert "skills add" not in guide


def test_no_ai_attribution():
    for text in (_guide(), README):
        assert "Co-Authored-By" not in text
        assert "Generated with" not in text


def test_ci_runs_agent_orchestrator_tests_after_teach_me():
    assert "Run agent-orchestrator tests" in CI
    assert "python3 -m pytest tests/agent-orchestrator -v" in CI
    assert CI.index("tests/teach-me") < CI.index("tests/agent-orchestrator")


PACKAGING = (ROOT / "plugins" / "agent-orchestrator" / "PACKAGING.md").read_text(encoding="utf-8")


def test_ai_rule_is_stated_as_current_not_as_a_todo():
    guide = _guide()
    section = guide.split("## Regla para la IA")[1].split("\n## ")[0]
    assert "solo sube la rama de su issue" in section
    assert "la persona integra" in section
    assert "actualiza esa regla" not in guide
    assert "needs that rule updated" not in PACKAGING
    assert "2026-11-29" in PACKAGING.split("fc7738bb")[1][:400]


def test_reasoning_column_matches_metrics_model():
    guide = _guide()
    def reasoning(tool):
        return [l for l in guide.splitlines() if l.startswith(f"| {tool} |")
                and l.count("|") == 6][0].split("|")[-2]
    for tool in ("Claude Code", "Codex", "pi"):
        assert "dentro de la salida" in reasoning(tool), tool
    assert "aparte" in reasoning("OpenCode")
    assert "no verificado" in reasoning("Antigravity").lower()


def test_uninstall_lists_state_and_project_leftovers():
    guide = _guide()
    for item in ("~/.agent-orchestrator/", "sessions/", "errors.log",
                 "<.git>/agent-orchestrator", ".agents/agents/",
                 ".agents/workflows/"):
        assert item in guide, item
    assert "no borra el estado" in guide


def test_install_is_idempotent():
    guide = _guide()
    assert "ln -sfn" in guide
    assert "si ya existe `~/.agent-orchestrator/src`" in guide


def test_packaging_records_approved_opencode_installation():
    assert "Open decision: ship an npm package" not in PACKAGING
    assert "Install OpenCode by linking the single plugin file" in PACKAGING


def test_antigravity_note_is_precise():
    guide = _guide()
    assert "agy 1.5.1" in guide
    assert "lectura fuera de la carpeta del repo se deniega" in guide
    assert "escritura fuera del worktree" in guide and "no verificada" in guide


def test_repo_state_uses_git_common_dir_and_describes_contents():
    guide = _guide()
    assert "git rev-parse --git-common-dir" in guide
    assert "--git-path agent-orchestrator" not in guide
    for item in ("runs/", "slots/", "issues/<N>.json", "issues/<N>.live-metrics.md"):
        assert item in guide, item
    assert "una prueba anterior con agy 1.5.1 (2026-11-06)" in guide
