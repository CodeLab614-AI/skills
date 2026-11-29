"""Copy the role and workflow templates into a repo's .agents/ folder."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import cli_registry, errors, hooks, paths

# template folder -> destination under .agents/
_MAP = (("agents", "agents"), ("workflows", "workflows"))


@dataclass
class InitResult:
    created: List[Path] = field(default_factory=list)
    kept: List[Path] = field(default_factory=list)
    hook: str = "skipped"  # pre-push hook: installed | chained | kept | updated | skipped
    hook_path: Optional[Path] = None


def init(repo: Path, templates_root: Optional[Path] = None) -> InitResult:
    """Copy templates/agents/*.md and templates/workflows/*.md; never overwrite."""
    repo = Path(repo)
    root = Path(templates_root) if templates_root else paths.skill_root() / "templates"
    result = InitResult()
    for src_dir, dst_dir in _MAP:
        source = root / src_dir
        if not source.is_dir():
            continue
        target = repo / ".agents" / dst_dir
        target.mkdir(parents=True, exist_ok=True)
        for template in sorted(source.glob("*.md")):
            dest = target / template.name
            try:
                with open(str(dest), "xb") as fh:  # exclusive: never overwrite or follow a symlink
                    fh.write(template.read_bytes())
                result.created.append(dest)
            except FileExistsError:
                result.kept.append(dest)
    try:
        installed = hooks.install_pre_push(repo)
        result.hook, result.hook_path = installed.status, installed.path
    except Exception as exc:  # noqa: BLE001 - the templates are already in place
        errors.log_error("init-hook", exc)
    return result


# ---- CLI subcommands ----

def _handle_init(args) -> dict:
    result = init(Path(args.repo))
    return {"ok": True, "created": [str(p) for p in result.created],
            "kept": [str(p) for p in result.kept], "hook": result.hook,
            "hook_path": str(result.hook_path) if result.hook_path else None}


def register(commands: dict) -> None:
    cli_registry.add(commands, "init", cli_registry.configure_repo, _handle_init)
