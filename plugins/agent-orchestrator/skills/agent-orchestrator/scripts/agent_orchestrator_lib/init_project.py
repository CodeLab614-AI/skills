"""Copy the role and workflow templates into a repo's .agents/ folder."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import paths

# template folder -> destination under .agents/
_MAP = (("agents", "agents"), ("workflows", "workflows"))


@dataclass
class InitResult:
    created: List[Path] = field(default_factory=list)
    kept: List[Path] = field(default_factory=list)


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
    return result
