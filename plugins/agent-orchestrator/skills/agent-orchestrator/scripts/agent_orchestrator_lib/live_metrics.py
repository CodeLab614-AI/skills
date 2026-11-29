"""Live metrics: one marked comment on the issue, created once and then edited."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from . import issue_window, paths, proc
from .errors import BlockedError

MARKER = "<!-- agent-orchestrator:metrics -->"


def _gh(args: List[str], cwd: Path) -> str:
    result = proc.run(["gh"] + args, cwd=cwd, timeout=60)
    if result.returncode != 0:
        detail = " ".join((result.stderr or result.stdout or "").split())[:300] or "sin detalle"
        raise BlockedError("gh_error", "Falló `gh %s`: %s" % (" ".join(args[:3]), detail))
    return result.stdout


def repo_slug(repo: Path) -> str:
    out = _gh(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], repo).strip()
    if "/" not in out:
        raise BlockedError("gh_error", "No pude saber el dueño/repositorio con `gh repo view`.")
    return out


def _json_values(text: str) -> list:
    """All JSON values in text; --paginate prints one array per page, back to back."""
    decoder, pos, values = json.JSONDecoder(), 0, []
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return values
        try:
            value, pos = decoder.raw_decode(text, pos)
        except ValueError:
            raise BlockedError("gh_error", "`gh api` devolvió una respuesta que no es JSON.")
        values.append(value)


def find_comment(slug: str, issue: int, cwd: Path) -> Optional[int]:
    """Id of OUR marked comment (author = the authenticated user); the oldest one if several.

    A marked comment written by someone else is never touched.
    """
    me = _gh(["api", "user", "-q", ".login"], cwd).strip()
    if not me:
        raise BlockedError("gh_error", "No pude saber el usuario autenticado con `gh api user`.")
    out = _gh(["api", "repos/%s/issues/%d/comments" % (slug, issue), "--paginate"], cwd)
    mine = []
    for page in _json_values(out):
        for comment in page if isinstance(page, list) else [page]:
            if not isinstance(comment, dict):
                continue
            body, user = comment.get("body"), comment.get("user")
            author = user.get("login") if isinstance(user, dict) else None
            if (isinstance(body, str) and body.startswith(MARKER) and author == me
                    and isinstance(comment.get("id"), int)):
                mine.append(comment["id"])
    return min(mine) if mine else None


def compose(issue: int, report_md: str, done: List[int], now: Optional[datetime] = None) -> str:
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    hechas = ", ".join("#%d" % n for n in done) if done else "ninguna"
    return "%s\n> **En vivo:** última actualización: %s · subissues hechas: %s\n\n%s" % (
        MARKER, stamp, hechas, report_md)


def post(repo: Path, issue: int, report_md: str) -> dict:
    """Create the marked comment, or edit it when it already exists."""
    window = issue_window.read(repo, issue) or {}
    done = [d["subissue"] for d in window.get("done", []) if isinstance(d, dict) and "subissue" in d]
    body = compose(issue, report_md, done)
    slug = repo_slug(repo)
    existing = find_comment(slug, issue, repo)
    body_file = paths.repo_state(repo) / "issues" / ("%d.live-metrics.md" % issue)
    body_file.parent.mkdir(parents=True, exist_ok=True)
    body_file.write_text(body, encoding="utf-8")
    if existing is None:
        _gh(["api", "-X", "POST", "repos/%s/issues/%d/comments" % (slug, issue),
             "-F", "body=@%s" % body_file], repo)
        return {"action": "created"}
    _gh(["api", "-X", "PATCH", "repos/%s/issues/comments/%d" % (slug, existing),
         "-F", "body=@%s" % body_file], repo)
    return {"action": "edited", "comment_id": existing}
