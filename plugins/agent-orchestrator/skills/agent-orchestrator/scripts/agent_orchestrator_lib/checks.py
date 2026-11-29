"""Requirement checks: tools, GitHub login and scope, remote, Python."""
from __future__ import annotations

import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

from . import cli_registry, proc

TESTED_GIT = "2.52.0"
TESTED_GH = "2.98.0"
MIN_PYTHON = (3, 9)


@dataclass
class Check:
    name: str
    ok: bool
    found: str
    needed: str
    fix: str


def _version(text: str) -> str:
    match = re.search(r"\d+(?:\.\d+)+", text)
    return match.group(0) if match else ""


def _tool(name: str, tested: str, fix: str, repo: Path) -> Check:
    result = proc.run([name, "--version"], cwd=repo)
    found = _version(result.stdout) if result.returncode == 0 else ""
    needed = "probado con %s" % tested
    if not found:
        return Check(name, False, "no encontrado", needed, fix)
    return Check(name, True, found, needed, "")


def check_requirements(repo: Path) -> List[Check]:
    repo = Path(repo)
    checks: List[Check] = []
    checks.append(_tool("git", TESTED_GIT, "Instala git: brew install git", repo))
    gh = _tool("gh", TESTED_GH, "Instala gh: brew install gh", repo)
    checks.append(gh)

    if gh.ok:
        auth = proc.run(["gh", "auth", "status"], cwd=repo)
        text = auth.stdout + "\n" + auth.stderr
        logged = auth.returncode == 0
        checks.append(Check("gh_auth", logged, "sesión iniciada" if logged else "sin sesión",
                            "sesión activa en GitHub", "" if logged else "Ejecuta: gh auth login"))
        scopes = re.search(r"[Tt]oken scopes:(.*)", text)
        listed = [x.strip().strip("'\" ") for x in scopes.group(1).split(",")] if scopes else []
        has_repo = "repo" in listed
        if not logged:
            found = "sin sesión"
        else:
            found = scopes.group(1).strip() if scopes else "sin datos"
        checks.append(Check("gh_scope_repo", logged and has_repo, found, "permiso repo",
                            "" if (logged and has_repo) else "Ejecuta: gh auth refresh -s repo"))
    else:
        fix = "Instala gh primero"
        checks.append(Check("gh_auth", False, "gh no disponible", "sesión activa en GitHub", fix))
        checks.append(Check("gh_scope_repo", False, "gh no disponible", "permiso repo", fix))

    remote = proc.run(["git", "remote", "get-url", "origin"], cwd=repo)
    url = remote.stdout.strip() if remote.returncode == 0 else ""
    is_github = bool(re.match(r"^(https?://([^/@]+@)?github\.com[/:]|(ssh://)?git@github\.com[:/])", url))
    checks.append(Check("github_remote", is_github, url or "sin remoto origin",
                        "remoto origin en github.com",
                        "" if is_github else "Agrega el remoto: git remote add origin <url de GitHub>"))

    py = sys.version_info
    py_ok = (py.major, py.minor) >= MIN_PYTHON
    checks.append(Check("python", py_ok, "%d.%d.%d" % (py.major, py.minor, py.micro),
                        "3.9 o superior", "" if py_ok else "Instala Python 3.9 o superior"))
    return checks


def run_check(repo: Path) -> dict:
    items = check_requirements(repo)
    return {"ok": all(c.ok for c in items), "checks": [asdict(c) for c in items]}


# ---- CLI subcommands ----

def _handle_check(args) -> dict:
    return run_check(Path(args.repo))


def register(commands: dict) -> None:
    cli_registry.add(commands, "check", cli_registry.configure_repo, _handle_check)
