"""Live metrics comment: one marked comment per issue, created once, then edited."""
from __future__ import annotations

import json
import re

import ao_helpers  # noqa: F401
from ao_helpers import cli_json, fake_bin, make_repo, run_cli

MARKER = "<!-- agent-orchestrator:metrics -->"

# Fake gh: state in $FAKE_GH_DIR (comments.json = list, log = one argv per line, bodies saved).
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
d = os.environ["FAKE_GH_DIR"]
a = sys.argv[1:]
with open(os.path.join(d, "log"), "a") as fh:
    fh.write(json.dumps(a) + "\n")
if os.path.exists(os.path.join(d, "fail")):
    sys.stderr.write("HTTP 403: forbidden\n")
    sys.exit(1)
cpath = os.path.join(d, "comments.json")
comments = json.load(open(cpath)) if os.path.exists(cpath) else []
def body():
    for x in a:
        if x.startswith("body=@"):
            return open(x[6:]).read()
if a[:2] == ["repo", "view"]:
    print("acme/widgets")
elif a[:2] == ["api", "user"]:
    print("me")
elif a[0] == "api" and "-X" not in a:
    # paginated output: two arrays back to back
    print(json.dumps(comments[:1])); print(json.dumps(comments[1:]))
elif a[0] == "api" and a[a.index("-X") + 1] == "POST":
    comments.append({"id": 100 + len(comments), "body": body(), "user": {"login": "me"}})
    json.dump(comments, open(cpath, "w")); print("{}")
elif a[0] == "api" and a[a.index("-X") + 1] == "PATCH":
    ep = [x for x in a if x.startswith("repos/")][0]
    cid = int(ep.rsplit("/", 1)[1])
    for c in comments:
        if c["id"] == cid:
            c["body"] = body()
    json.dump(comments, open(cpath, "w")); print("{}")
'''


def _setup(home, tmp_path, monkeypatch, comments=None):
    d = tmp_path / "ghstate"
    d.mkdir()
    if comments is not None:
        (d / "comments.json").write_text(json.dumps(comments), encoding="utf-8")
    monkeypatch.setenv("FAKE_GH_DIR", str(d))
    fake_bin(tmp_path, "gh", FAKE_GH)
    repo = make_repo(tmp_path)
    assert cli_json(run_cli("issue-window", "start", "--issue", "8", "--tool", "claude",
                            "--session-id", "s1", "--repo", str(repo)))["ok"]
    return repo, d


def _post(repo):
    return run_cli("metrics", "--issue", "8", "--post", "--repo", str(repo))


def _comments(d):
    return json.loads((d / "comments.json").read_text(encoding="utf-8"))


def _log(d):
    return [json.loads(x) for x in (d / "log").read_text(encoding="utf-8").splitlines()]


def test_done_records_subissues_and_dedupes(home, tmp_path, monkeypatch):
    repo, _ = _setup(home, tmp_path, monkeypatch)
    for sub in ("21", "22", "21"):
        p = run_cli("issue-window", "done", "--issue", "8", "--task", "13", "--subissue", sub,
                    "--repo", str(repo))
        assert cli_json(p)["ok"] is True
    from agent_orchestrator_lib import issue_window
    assert [d["subissue"] for d in issue_window.read(repo, 8)["done"]] == [21, 22]


def test_done_without_window_is_refused(home, tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    p = run_cli("issue-window", "done", "--issue", "8", "--task", "1", "--subissue", "2", "--repo", str(repo))
    assert p.returncode == 2 and cli_json(p)["error"]["code"] == "no_window"


def test_post_creates_one_marked_comment(home, tmp_path, monkeypatch):
    repo, d = _setup(home, tmp_path, monkeypatch)
    run_cli("issue-window", "done", "--issue", "8", "--task", "1", "--subissue", "21", "--repo", str(repo))
    p = _post(repo)
    assert p.returncode == 0, p.stdout + p.stderr
    assert cli_json(p)["ok"] is True
    (c,) = _comments(d)
    lines = c["body"].split("\n")
    assert lines[0] == MARKER
    assert re.fullmatch(r"> \*\*En vivo:\*\* última actualización: \d{4}-\d\d-\d\d \d\d:\d\d UTC"
                        r" · subissues hechas: #21", lines[1])
    assert "## Métricas del issue #8" in c["body"]
    posts = [x for x in _log(d) if "-X" in x]
    assert posts[0][:4] == ["api", "-X", "POST", "repos/acme/widgets/issues/8/comments"]


def test_post_twice_edits_not_duplicates(home, tmp_path, monkeypatch):
    repo, d = _setup(home, tmp_path, monkeypatch)
    assert _post(repo).returncode == 0
    assert _post(repo).returncode == 0
    assert len(_comments(d)) == 1
    methods = [x[x.index("-X") + 1] for x in _log(d) if "-X" in x]
    assert methods == ["POST", "PATCH"]
    patch = [x for x in _log(d) if "PATCH" in x][0]
    assert "repos/acme/widgets/issues/comments/100" in patch


def test_existing_marked_comment_on_later_page_is_edited(home, tmp_path, monkeypatch):
    other = {"id": 5, "body": "hola", "user": {"login": "x"}}
    mine = {"id": 77, "body": MARKER + "\nviejo", "user": {"login": "me"}}
    repo, d = _setup(home, tmp_path, monkeypatch, [other, mine])
    assert _post(repo).returncode == 0
    assert len(_comments(d)) == 2
    assert _comments(d)[1]["body"].startswith(MARKER + "\n> **En vivo:**")
    assert any("issues/comments/77" in " ".join(x) for x in _log(d))
    assert "--paginate" in [x for x in _log(d) if "repos/acme/widgets/issues/8/comments" in x][0]


def test_no_done_subissues_says_ninguna(home, tmp_path, monkeypatch):
    repo, d = _setup(home, tmp_path, monkeypatch)
    _post(repo)
    assert "subissues hechas: ninguna" in _comments(d)[0]["body"]


def test_gh_failure_exits_2_in_spanish(home, tmp_path, monkeypatch):
    repo, d = _setup(home, tmp_path, monkeypatch)
    (d / "fail").write_text("x", encoding="utf-8")
    p = _post(repo)
    assert p.returncode == 2
    assert "Traceback" not in p.stderr + p.stdout
    err = cli_json(p)["error"]
    assert err["code"] == "gh_error" and "gh" in err["message"] and "forbidden" in err["message"]


def test_out_still_works_and_post_or_out_required(home, tmp_path, monkeypatch):
    repo, _ = _setup(home, tmp_path, monkeypatch)
    out = tmp_path / "r.md"
    p = run_cli("metrics", "--issue", "8", "--out", str(out), "--repo", str(repo))
    assert cli_json(p)["ok"] is True and out.read_text(encoding="utf-8").startswith("## Métricas")
    p = run_cli("metrics", "--issue", "8", "--repo", str(repo))
    assert p.returncode == 2 and cli_json(p)["error"]["code"] == "bad_input"


def test_post_and_out_together(home, tmp_path, monkeypatch):
    repo, d = _setup(home, tmp_path, monkeypatch)
    out = tmp_path / "r.md"
    p = run_cli("metrics", "--issue", "8", "--post", "--out", str(out), "--repo", str(repo))
    assert cli_json(p)["ok"] is True and out.is_file() and len(_comments(d)) == 1


def test_foreign_marked_comment_is_never_edited(home, tmp_path, monkeypatch):
    foreign = {"id": 5, "body": MARKER + "\najeno", "user": {"login": "intruso"}}
    repo, d = _setup(home, tmp_path, monkeypatch, [foreign])
    assert _post(repo).returncode == 0
    assert _post(repo).returncode == 0
    cs = _comments(d)
    assert len(cs) == 2 and cs[0]["body"] == MARKER + "\najeno"
    assert cs[1]["user"]["login"] == "me" and "En vivo" in cs[1]["body"]
    methods = [x[x.index("-X") + 1] for x in _log(d) if "-X" in x]
    assert methods == ["POST", "PATCH"]
    assert any("issues/comments/101" in " ".join(x) for x in _log(d))


def test_oldest_own_comment_is_edited(home, tmp_path, monkeypatch):
    mk = lambda i: {"id": i, "body": MARKER + "\nv", "user": {"login": "me"}}
    repo, d = _setup(home, tmp_path, monkeypatch, [mk(9), mk(3)])
    assert _post(repo).returncode == 0
    assert any("issues/comments/3" in " ".join(x) for x in _log(d))


def test_reopened_window_keeps_done(home, tmp_path, monkeypatch):
    repo, _ = _setup(home, tmp_path, monkeypatch)
    run_cli("issue-window", "done", "--issue", "8", "--task", "1", "--subissue", "21", "--repo", str(repo))
    run_cli("issue-window", "finish", "--issue", "8", "--repo", str(repo))
    from agent_orchestrator_lib import issue_window
    w = issue_window.start(repo, 8, "claude", "s2")
    assert w["finished_at"] is None and [d["subissue"] for d in w["done"]] == [21]
