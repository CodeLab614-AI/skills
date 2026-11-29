"""guard: block push and integration into main.

The command is parsed (quotes respected), never searched as text: `echo 'git push origin main'`
is not a push. Applies to the Orchestrator and to workers alike. On any internal error the
command is allowed and the error is logged: a guard must never break a session.

This is layer 1 (text). Layer 2 is the git `pre-push` hook installed by `init` (hooks.py), which
sees what git really pushes. What a text parser cannot express is left to layer 2: shell
variables (`git push origin $BR`), scripts or Makefiles that call git, other programs that push
(libgit2, IDEs), `GIT_CONFIG_*` environment variables and aliases defined after the check.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import cli_registry, errors, hooks, proc

TOOLS = ("claude", "codex", "antigravity", "opencode", "pi")
MAX_DEPTH = 3


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""


ALLOW = Verdict(True, "")


def _deny(reason: str) -> Verdict:
    return Verdict(False, "agent-orchestrator: bloqueado: " + reason)


# ---- splitting ---------------------------------------------------------------------------------

def split_commands(command: str) -> List[str]:
    """Split on ; && || | & newlines, (), backticks outside quotes. Raises ValueError on open quotes."""
    segments: List[str] = []
    buf: List[str] = []
    quote = ""
    i, n = 0, len(command)

    def flush() -> None:
        text = "".join(buf).strip()
        if text:
            segments.append(text)
        del buf[:]

    while i < n:
        ch = command[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = ""
        elif quote == '"':
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                i += 1
                buf.append(command[i])
            elif ch == '"':
                quote = ""
        elif ch == "\\" and i + 1 < n:
            buf.append(ch + command[i + 1])
            i += 1
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch == "#" and (not buf or buf[-1] in " \t"):
            while i < n and command[i] != "\n":
                i += 1
            continue
        elif ch in ";|\n()`":
            flush()
        elif ch == "&":
            prev = command[i - 1] if i else ""
            nxt = command[i + 1] if i + 1 < n else ""
            if prev in "<>" or nxt == ">":
                buf.append(ch)
            else:
                flush()
        else:
            buf.append(ch)
        i += 1
    if quote:
        raise ValueError("unterminated quote in command")
    flush()
    return segments


# ---- per-command rules -------------------------------------------------------------------------

_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_REDIRECT = re.compile(r"^\d*[<>]+&?\d*$")
_GIT_OPT_WITH_VALUE = ("--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env")
_PUSH_OPT_WITH_VALUE = ("-o", "--push-option", "--receive-pack", "--exec")
# wrapper -> (flags that take a value, number of leading positionals)
_WRAPPERS: Dict[str, Tuple[frozenset, int]] = {
    "env": (frozenset(("-u", "-C", "-S", "--unset", "--chdir", "--split-string")), 0),
    "command": (frozenset(), 0), "builtin": (frozenset(), 0), "exec": (frozenset(("-a",)), 0),
    "time": (frozenset(("-f", "-o", "--format", "--output")), 0), "nohup": (frozenset(), 0),
    "nice": (frozenset(("-n", "--adjustment")), 0), "setsid": (frozenset(), 0),
    "stdbuf": (frozenset(("-i", "-o", "-e", "--input", "--output", "--error")), 0),
    "timeout": (frozenset(("-s", "-k", "--signal", "--kill-after")), 1),
    "sudo": (frozenset(("-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "-R")), 0),
    "doas": (frozenset(("-u", "-C")), 0),
    "xargs": (frozenset(("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a")), 0),
}
# Common git verbs that are never aliases: skip the config lookup for them.
_PLAIN_VERBS = frozenset((
    "status log diff add show fetch checkout switch branch stash restore tag remote clone init rm mv "
    "clean describe blame grep rev-parse rev-list ls-files ls-tree cat-file worktree config help "
    "version bisect reflog shortlog submodule apply format-patch push merge rebase commit pull "
    "cherry-pick revert reset update-ref am").split())
# verbs that move the checked-out branch: refused while on main
_MAIN_WRITE = {"merge": "git merge", "rebase": "git rebase", "commit": "git commit", "pull": "git pull",
               "cherry-pick": "git cherry-pick", "revert": "git revert", "am": "git am", "reset": "git reset"}
_SAFE_FLAGS = ("--abort", "--quit", "--continue", "--skip")
_RESET_MODES = ("--hard", "--soft", "--mixed", "--keep", "--merge")


class _State:
    """Where the commands run and which branch each directory is on after the earlier segments."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = Path(cwd)
        self.origin = Path(cwd)
        self.branch: Dict[str, Optional[str]] = {}
        self.protected: Dict[str, frozenset] = {}
        self.hooks_dir: Optional[Path] = None
        self.hooks_known = False


def _norm(directory: Path) -> Path:
    return Path(os.path.normpath(str(directory)))


def _git_out(directory: Path, fallback: Path, *argv: str) -> Tuple[int, str]:
    where = directory if directory.is_dir() else fallback
    result = proc.run(["git", "-C", str(where)] + list(argv), cwd=where)
    return result.returncode, result.stdout.strip()


def _config(state: _State, directory: Path, key: str) -> List[str]:
    code, out = _git_out(directory, state.origin, "config", "--get-all", key)
    return [line for line in out.splitlines() if line] if code == 0 else []


def _current_branch(state: _State, directory: Path) -> Optional[str]:
    key = str(directory)
    if key not in state.branch:
        code, out = _git_out(directory, state.origin, "rev-parse", "--abbrev-ref", "HEAD")
        state.branch[key] = out if code == 0 and out else None
    return state.branch[key]


def _protected(state: _State, directory: Path) -> frozenset:
    """Lower-case names of the principal branch: main, master and the branch origin/HEAD points to."""
    key = str(directory)
    if key not in state.protected:
        names = {"main", "master"}
        code, out = _git_out(directory, state.origin, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        if code == 0 and out:
            names.add(out.split("/", 1)[-1].lower())
        state.protected[key] = frozenset(names)
    return state.protected[key]


def _ref_name(ref: str) -> str:
    """`+HEAD:refs/heads/Main` -> `main`; a plain name -> itself, lower-cased."""
    ref = ref.lstrip("+")
    ref = (ref.split(":", 1)[1] if ":" in ref else ref).lower()
    if ref.startswith("refs/"):
        ref = ref[5:]
    if ref.startswith("heads/"):
        ref = ref[6:]
    return ref


def _on_main(state: _State, directory: Path) -> bool:
    branch = _current_branch(state, directory)
    return branch is not None and branch.lower() in _protected(state, directory)


def _unwrap(tokens: List[str]) -> List[str]:
    """Drop assignments and wrapper commands (timeout, sudo -u x, env -u X, xargs -I {} ...)."""
    while tokens:
        head = tokens[0]
        if _ASSIGN.match(head):
            tokens = tokens[1:]
            continue
        wrapper = _WRAPPERS.get(os.path.basename(head))
        if wrapper is None:
            break
        flags, positionals = wrapper
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            if tok == "--":
                i += 1
                break
            if tok.startswith("-") and len(tok) > 1:
                i += 2 if tok in flags else 1
            elif os.path.basename(head) == "env" and _ASSIGN.match(tok):
                i += 1
            elif positionals > 0:
                positionals -= 1
                i += 1
            else:
                break
        tokens = tokens[i:]
    return tokens


def _check_git(args: List[str], state: _State, depth: int) -> Verdict:
    directory = state.cwd
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        if opt == "-C" and i + 1 < len(args):
            directory = _norm(directory / os.path.expanduser(args[i + 1]))
            i += 2
        elif opt == "-c" and i + 1 < len(args):
            setting = args[i + 1].lower()
            if setting.startswith("alias."):
                return _deny("git -c alias.*: un alias puede esconder un push a main.")
            if setting.startswith("core.hookspath"):
                return _deny("no se puede cambiar core.hooksPath: el hook pre-push protege main.")
            i += 2
        elif opt.startswith("--config-env"):
            return _deny("git --config-env puede cambiar core.hooksPath: el hook pre-push protege main.")
        elif opt in _GIT_OPT_WITH_VALUE:
            i += 2
        else:
            i += 1
    if i >= len(args):
        return ALLOW
    verb, rest = args[i], args[i + 1:]
    if verb in ("send-pack", "receive-pack", "http-push"):
        return _deny("git %s empuja sin pasar por el hook que protege main. Usa git push de la rama del issue." % verb)
    if verb == "push":
        return _check_push(rest, directory, state)
    if verb in ("checkout", "switch"):
        return _check_checkout(rest, directory, state)
    if verb in _MAIN_WRITE:
        if any(a in _SAFE_FLAGS for a in rest):
            return ALLOW
        if verb == "reset" and not any(a in _RESET_MODES for a in rest):
            return ALLOW
        if _on_main(state, directory):
            return _deny("%s en la rama main. Trabaja en la rama del issue." % _MAIN_WRITE[verb])
        return ALLOW
    if verb == "update-ref":
        prot = _protected(state, directory)
        if any(_ref_name(a) in prot for a in rest if not a.startswith("-")):
            return _deny("git update-ref sobre main. Trabaja en la rama del issue.")
        return ALLOW
    if verb == "branch":
        words = [a for a in rest if not a.startswith("-")]
        forced = any(a in ("-f", "--force", "-M", "-m", "--move", "-C", "--copy") for a in rest)
        if forced and any(_ref_name(w) in _protected(state, directory) for w in words):
            return _deny("git branch -f/-m sobre main. Trabaja en la rama del issue.")
        return ALLOW
    if verb == "config":
        lowered = [a.lower() for a in rest]
        if any(a in ("-e", "--edit") for a in lowered):
            return _deny("no se puede editar la configuración de git: el hook pre-push protege main.")
        for j, a in enumerate(lowered):
            if a.startswith("alias.") or a.startswith("core.hookspath"):
                writes = j + 1 < len(lowered) or "--unset" in lowered
                if writes:
                    return _deny("no se pueden cambiar alias ni core.hooksPath: el hook pre-push protege main.")
        return ALLOW
    if verb not in _PLAIN_VERBS and depth < MAX_DEPTH:
        values = _config(state, directory, "alias." + verb)
        if values:
            expansion = values[0]
            if expansion.startswith("!"):
                return _check_segments(" ".join([expansion[1:]] + [shlex.quote(a) for a in rest]), state, depth + 1)
            return _check_git(["-C", str(directory)] + shlex.split(expansion) + rest, state, depth + 1)
    return ALLOW


def _check_checkout(rest: List[str], directory: Path, state: _State) -> Verdict:
    """Track the branch the next segments run on (assuming the earlier ones succeed)."""
    target = None
    new_flags = ("-b", "-B", "-c", "-C", "--orphan")
    for j, a in enumerate(rest):
        if a == "--":
            break
        if a in new_flags and j + 1 < len(rest):
            if a in ("-B", "-C") and _ref_name(rest[j + 1]) in _protected(state, directory):
                return _deny("mover la rama main. Trabaja en la rama del issue.")
            state.branch[str(directory)] = rest[j + 1]
            return ALLOW
        if not a.startswith("-") and target is None:
            target = a
    if target is not None and "--" not in rest:
        code, _ = _git_out(directory, state.origin, "rev-parse", "--verify", "--quiet", "refs/heads/" + target)
        if code == 0:
            state.branch[str(directory)] = target
    return ALLOW


def _check_push(rest: List[str], directory: Path, state: _State) -> Verdict:
    prot = _protected(state, directory)
    positional: List[str] = []
    repo = None
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in ("--all", "--mirror"):
            return _deny("git push %s alcanzaría main. Sube solo la rama del issue." % arg)
        if arg == "--no-verify":
            return _deny("git push --no-verify salta el hook que protege main.")
        if arg == "--repo" and i + 1 < len(rest):
            repo = rest[i + 1]
            i += 2
            continue
        if arg.startswith("--repo="):
            repo = arg.split("=", 1)[1]
        elif arg in _PUSH_OPT_WITH_VALUE:
            i += 2
            continue
        elif not arg.startswith("-") and not _REDIRECT.match(arg):
            positional.append(arg)
        i += 1
    if repo is None and positional:
        repo, refspecs = positional[0], positional[1:]
    else:
        refspecs = positional
    branch = _current_branch(state, directory)
    on_protected = branch is not None and branch.lower() in prot
    if refspecs:
        for spec in refspecs:
            name = _ref_name(spec)
            if name in prot:
                return _deny("push a %s. Sube solo la rama del issue." % name)
            if on_protected and (name == "head" or name.endswith("*")):
                return _deny("push a %s. Sube solo la rama del issue." % branch)
        return ALLOW  # `git push origin $BR` cannot be expanded here: layer 2 covers it
    if on_protected:
        return _deny("push a %s. Sube solo la rama del issue." % branch)
    if branch is None:
        return ALLOW
    return _push_default(state, directory, repo, branch, prot)


def _push_default(state: _State, directory: Path, remote: Optional[str], branch: str, prot: frozenset) -> Verdict:
    """Where a push with no refspec goes, from git config (no network)."""
    if remote is None:
        for key in ("branch.%s.pushRemote" % branch, "remote.pushDefault", "branch.%s.remote" % branch):
            found = _config(state, directory, key)
            if found:
                remote = found[-1]
                break
        remote = remote or "origin"
    for spec in _config(state, directory, "remote.%s.push" % remote):
        if _ref_name(spec) in prot:
            return _deny("push a %s. Sube solo la rama del issue." % _ref_name(spec))
    mode = (_config(state, directory, "push.default") or ["simple"])[-1]
    if mode in ("upstream", "tracking"):
        merge = _config(state, directory, "branch.%s.merge" % branch)
        if merge and _ref_name(merge[-1]) in prot:
            return _deny("push a %s. Sube solo la rama del issue." % _ref_name(merge[-1]))
    elif mode == "matching":
        for name in sorted(prot):
            code, _ = _git_out(directory, state.origin, "rev-parse", "--verify", "--quiet", "refs/heads/" + name)
            if code == 0:
                return _deny("push a %s. Sube solo la rama del issue." % name)
    return ALLOW




def _check_gh(args: List[str], prot: frozenset) -> Verdict:
    words: List[str] = []
    i = 0
    while i < len(args):
        if args[i] in ("-R", "--repo", "--hostname"):
            i += 2
            continue
        if not args[i].startswith("-"):
            words.append(args[i])
        i += 1
    integrate = "La integración la hace la persona."
    if words[:2] == ["pr", "merge"]:
        return _deny("integrar en main (gh pr merge). " + integrate)
    if words[:1] == ["api"]:
        for word in words[1:]:
            if re.search(r"/merges?(\?.*)?$", word):
                return _deny("integrar en main (gh api .../merge). " + integrate)
        if any("mergePullRequest" in a or "enablePullRequestAutoMerge" in a for a in args):
            return _deny("integrar en main (gh api graphql mergePullRequest). " + integrate)
        method = ""
        for j, a in enumerate(args):
            if a in ("-X", "--method") and j + 1 < len(args):
                method = args[j + 1].upper()
        writes = (method not in ("", "GET")) or any(
            a in ("-f", "-F", "--field", "--raw-field", "--input") for a in args)
        names = "|".join(re.escape(n) for n in sorted(prot))
        pattern = re.compile(r"refs/heads(?:/|%2F)(?:" + names + r")(?![\w./-])", re.IGNORECASE)
        if writes and any(pattern.search(a) for a in args):
            return _deny("gh api que modifica refs/heads/main. " + integrate)
    return ALLOW


_GIT_ENV = re.compile(r"^GIT_CONFIG[A-Z0-9_]*=")
_WRITERS = frozenset(("rm", "mv", "cp", "ln", "chmod", "chown", "tee", "truncate", "sed", "dd", "install",
                      "touch", "unlink", "rmdir", "perl", "ed", "ex", "awk", "gawk"))
_HOOK_TEXT = re.compile(r"pre-push|(^|/)\.git/(hooks(/|$)|config$)|(^|/)\.git/?$")
_REDIRECT_TO = re.compile(r"^[^>\s]*>>?\|?(\S*)$")
_TAMPER = "no se puede tocar el hook pre-push, core.hooksPath ni la configuración de git: protegen main."


def _hook_dir(state: _State) -> Optional[Path]:
    if not state.hooks_known:
        state.hooks_known = True
        try:
            state.hooks_dir = hooks.hooks_dir(state.origin)
        except Exception as exc:  # noqa: BLE001
            errors.log_error("guard", exc)
    return state.hooks_dir


def _touches_hooks(path: str, state: _State) -> bool:
    if _HOOK_TEXT.search(path):
        return True
    absolute = _norm(state.cwd / os.path.expanduser(path))
    directory = _hook_dir(state)
    return directory is not None and (absolute == directory or directory in absolute.parents)


def _tampering(raw: List[str], tokens: List[str], state: _State) -> bool:
    """Commands that would switch layer 2 off: GIT_CONFIG_*, edits of the hook, hooks dir or .git/config."""
    if any(_GIT_ENV.match(t) for t in raw):
        return True
    if raw and os.path.basename(raw[0]) in ("export", "declare", "typeset") and any(
            t.startswith("GIT_CONFIG") for t in raw[1:]):
        return True
    for j, tok in enumerate(raw):  # redirections: > f, >> f, >f, : > f
        match = _REDIRECT_TO.match(tok)
        if match:
            target = match.group(1) or (raw[j + 1] if j + 1 < len(raw) else "")
            if target and not target.startswith("&") and _touches_hooks(target, state):
                return True
    if tokens and os.path.basename(tokens[0]) in _WRITERS:
        return any(not a.startswith("-") and _touches_hooks(a, state) for a in tokens[1:])
    if tokens and os.path.basename(tokens[0]) == "find":
        return _find_tampering(tokens[1:], state)
    return False


_FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")


def _find_tampering(args: List[str], state: _State) -> bool:
    """`find <tree or pattern reaching the hook> -delete` or `-exec <writer> ... {} ;|+`."""
    destructive = "-delete" in args
    for j, arg in enumerate(args):
        if arg in _FIND_EXEC:
            command = args[j + 1] if j + 1 < len(args) else ""
            if os.path.basename(command) in _WRITERS or os.path.basename(command) in ("sh", "bash", "zsh"):
                destructive = True
    if not destructive:
        return False
    reaches = [a for a in args if not a.startswith("-") and a not in ("{}", ";", "+", "\\;", "(", ")", "!")]
    return any(_touches_hooks(a, state) or "pre-push" in a or ".git" in a for a in reaches)


def _run_command(tokens: List[str], state: _State, depth: int) -> Verdict:
    unwrapped = _unwrap([t for t in tokens if not _REDIRECT.match(t)])
    if _tampering(tokens, unwrapped, state):
        return _deny(_TAMPER)
    tokens = _unwrap([t for t in tokens if not _REDIRECT.match(t)])
    if not tokens:
        return ALLOW
    name = os.path.basename(tokens[0])
    if name == "cd" and len(tokens) > 1:
        state.cwd = _norm(state.cwd / os.path.expanduser(tokens[1]))
    elif name == "git":
        return _check_git(tokens[1:], state, depth)
    elif name == "gh":
        return _check_gh(tokens[1:], _protected(state, state.cwd))
    elif depth < MAX_DEPTH:
        if name == "eval":
            return _check_segments(" ".join(tokens[1:]), state, depth + 1)
        if name in ("bash", "sh", "zsh"):
            for j, tok in enumerate(tokens[1:-1], start=1):
                if tok.startswith("-") and not tok.startswith("--") and "c" in tok:
                    return _check_segments(tokens[j + 1], state, depth + 1)
        if name == "find":
            for j, tok in enumerate(tokens):
                if tok in ("-exec", "-execdir", "-ok", "-okdir"):
                    inner = []
                    for nxt in tokens[j + 1:]:
                        if nxt in (";", "+"):
                            break
                        inner.append(nxt)
                    verdict = _run_command(inner, state, depth + 1)
                    if not verdict.allowed:
                        return verdict
    return ALLOW


def substitutions(command: str) -> List[str]:
    """Bodies of $(...) and `...`, also inside double quotes (not inside single quotes)."""
    found: List[str] = []
    quote = ""
    i, n = 0, len(command)
    while i < n:
        ch = command[i]
        if quote == "'":
            if ch == "'":
                quote = ""
        elif ch == "\\":
            i += 1
        elif ch == "'" and not quote:
            quote = "'"
        elif ch == '"':
            quote = "" if quote == '"' else '"'
        elif ch == "$" and command[i + 1:i + 2] == "(":
            depth, j, inner_quote = 1, i + 2, ""
            while j < n and depth:
                c = command[j]
                if inner_quote:
                    if c == inner_quote:
                        inner_quote = ""
                elif c in "'\"":
                    inner_quote = c
                elif c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                j += 1
            if depth:
                raise ValueError("unterminated $( in command")
            found.append(command[i + 2:j - 1])
            i = j - 1
        elif ch == "`":
            j = command.find("`", i + 1)
            if j < 0:
                raise ValueError("unterminated backtick in command")
            found.append(command[i + 1:j])
            i = j
        i += 1
    return found


def _check_segments(command: str, state: _State, depth: int) -> Verdict:
    for inner in substitutions(command):
        verdict = _check_segments(inner, state, depth + 1) if depth < MAX_DEPTH else ALLOW
        if not verdict.allowed:
            return verdict
    for segment in split_commands(command):
        verdict = _run_command(shlex.split(segment), state, depth)
        if not verdict.allowed:
            return verdict
    return ALLOW


def check_command(command: str, cwd: Path) -> Verdict:
    """Deny a command that pushes or integrates into main; allow everything else, also on error."""
    try:
        return _check_segments(command, _State(Path(cwd)), 0)
    except Exception as exc:  # noqa: BLE001 - a guard never breaks the session
        errors.log_error("guard", exc)
        return ALLOW


# ---- hook payloads and output ------------------------------------------------------------------

def payload_command(tool: str, payload: Any, default_cwd: Path) -> Optional[Tuple[str, Path]]:
    """The shell command and its working directory, or None when the call is not a shell command."""
    if tool not in TOOLS:
        raise ValueError("unknown tool: %s" % tool)
    if not isinstance(payload, dict):
        raise ValueError("the hook payload is not a JSON object")
    cwd = payload.get("cwd")
    if tool in ("claude", "codex"):
        name = payload.get("tool_name")
        if name is not None and name != "Bash":
            return None
        data = payload.get("tool_input")
        command = data.get("command") if isinstance(data, dict) else None
    elif tool == "antigravity":
        call = payload.get("toolCall")
        if not isinstance(call, dict):
            raise ValueError("no toolCall in the payload")
        if call.get("name") not in (None, "run_command"):
            return None
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        command = args.get("CommandLine")
        cwd = args.get("Cwd") or cwd
    else:
        command = payload.get("command")
    if not isinstance(command, str):
        raise ValueError("no shell command in the payload")
    return command, Path(cwd) if isinstance(cwd, str) and cwd else default_cwd


def render(tool: str, verdict: Verdict) -> str:
    """The tool's own deny output; empty when the command is allowed."""
    if verdict.allowed:
        return ""
    if tool in ("claude", "codex"):
        out: Mapping[str, Any] = {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": verdict.reason}}
    elif tool == "antigravity":
        out = {"decision": "deny", "reason": verdict.reason}
    else:  # opencode and pi adapters read this and throw / block themselves
        out = {"block": True, "reason": verdict.reason}
    return json.dumps(out, ensure_ascii=False)


# ---- CLI subcommands ----

def _guard_args(parser):
    parser.add_argument("--tool", default="")


def _handle_guard(args) -> dict:
    """Hook entry: prints the tool's deny output (nothing when allowed); never fails the command."""
    try:
        data = json.loads(sys.stdin.read())
        found = payload_command(args.tool, data, Path.cwd())
        if found is not None:
            text = render(args.tool, check_command(found[0], found[1]))
            if text:
                sys.stdout.write(text + "\n")
    except BaseException as exc:  # noqa: BLE001 - a guard must never break the session
        errors.log_error("guard", exc)
    raise SystemExit(0)


def register(commands: dict) -> None:
    cli_registry.add(commands, "guard", _guard_args, _handle_guard)
