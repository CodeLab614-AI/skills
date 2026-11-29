# agent-orchestrator fase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the `agent-orchestrator` plugin for Claude Code, Codex, OpenCode, pi and Antigravity: every chat the person opens by hand starts as the Orchestrator, works by issue on its own branch, launches workers and independent reviewers (max 5 at once), opens the PR, posts real metrics on the issue and never integrates into `main`.

**Architecture:** One plugin folder, `plugins/agent-orchestrator/`, holds a thin adapter per tool (hooks/plugin/extension files) and one shared Python CLI, `agent_orchestrator.py`, that does all the logic: the session-start context, the git guard, requirement checks, project init, worktrees per subtask, the worker launcher with a 5-slot limit, the metrics readers per tool, the active-time timeline, the price table and the issue report. Adapters only call the CLI and translate its output to each tool's hook format. Role prompts and workflows are Markdown templates copied into the target repo's `.agents/` on first execution.

**Tech Stack:** Python 3.9+, standard library only (incl. `sqlite3`); pytest (repo standard); JSON hook files; a JS plugin (OpenCode v2 API); a TS extension (pi). `gh` and `git` as external commands.

**Spec:** GitHub issue #8, https://github.com/CodeLab614-AI/skills/issues/8 (the issue is the design document). Live test results of 2026-11-29 are in Engram memory `skills/agent-orchestrator/pruebas-en-vivo` and summarized in the issue table «Cómo se activa en cada herramienta».

## Global Constraints

- Python 3.9 or newer, standard library only; no `pip install`. Tests never touch the network (the repo's offline guard, `tests/offline/`) and never run a real agent tool: they use fake binaries on `PATH`.
- Everything technical in English (code, file names, branches, commit messages, JSON keys, templates). Text shown to the person (issue report, CLI messages meant for the person) in Spanish.
- Every name carries the prefix `agent-`: plugin `agent-orchestrator`, roles `agent-*.md`, workflows `agent-flow-*.md`.
- Worker marker: environment variable `AGENT_ORCHESTRATOR_ROLE=worker`. With it, session-start prints nothing.
- Maximum 5 agents at once per repository, whatever the tool.
- Never push to `main`, never integrate into `main`; only the issue branch is pushed. Local merges of auxiliary task branches into the issue branch are allowed.
- Never reorder or edit hooks that already exist in the person's config; the plugin only ships its own files. Never write Codex hook trust by hand.
- No AI attribution in commits or PRs. One commit per task, Conventional Commits `feat(agent-orchestrator): …`, `docs(agent-orchestrator): …`, `test(agent-orchestrator): …`, `ci: …`. No push (the person pushes this branch).
- A hook script must never break a session: on any internal error it prints nothing and exits 0 (session-start) or allows (guard), and writes the error to `~/.agent-orchestrator/errors.log`.
- Tested versions (from the issue): Claude Code 2.1.332, Codex 0.172.0, OpenCode 2.0.10, pi 1.5.0, Antigravity 1.5.18, gh 2.98.0, git 2.52.0. macOS only; Windows out of scope.
- Metrics are never invented: a missing value is shown as «sin datos», a model without price as «sin precio».

## Review Focus

1. A hook receives empty stdin, invalid JSON or an unknown tool: the session must still start (no output, exit 0) and the error is logged (test in Task 3).
2. Push variants that reach `main`: `git push` with no arguments while on `main`, `git -C <path> push origin HEAD:main`, `git push origin +feat:refs/heads/main`, `git push --force origin main`, `git push origin --all`; all must be denied, while `git push -u origin feat/8-x` is allowed (test in Task 4).
3. A worker process that crashes or is killed: its slot is freed (dead PID or older than 3 hours) and the run record says `exit_code` unknown, not success (test in Task 6).
4. A run whose session log cannot be found (tool wrote none, different home, wrong session id): the report shows «sin datos» for that agent instead of zeros (test in Task 8).
5. Paths with spaces or accents in the repo or worktree path: launcher and worktree commands use argv lists, never shell strings (tests in Tasks 6 and 7).

---

### Task 1: Packaging spike — install a probe plugin locally in the five tools

Purpose: replace every «por comprobar» about installation with facts before writing the real adapters. Manual task with the person present: installing a plugin changes each tool's config. **Ask the person before each install and uninstall everything at the end.** No unit tests; the deliverable is a facts file.

**Files:**
- Create: `plugins/agent-orchestrator/.claude-plugin/plugin.json`, `plugins/agent-orchestrator/.codex-plugin/plugin.json`, probe hook files per tool, `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json`
- Create: `plugins/agent-orchestrator/PACKAGING.md`

**Produces (facts recorded in `PACKAGING.md`, one row per tool):** exact install and uninstall commands from a local path and from `CodeLab614-AI/skills`; how a hook command finds the plugin root (env var such as `CLAUDE_PLUGIN_ROOT`, or relative path); where the plugin is copied; the session-id field name in the start payload; whether a pre-command hook exists and its deny output format; for Codex, the hooks file path inside a plugin and whether it may share `hooks/hooks.json` with Claude Code (Claude's output has `sessionTitle`, which Codex's schema rejects); for Codex and Antigravity, the trust/approval screen seen.

- [ ] **Step 1:** Write the probe: the same keyword hook used in the 2026-11-29 live test, packaged as a plugin for each tool, plus the two marketplace files pointing at `./plugins/agent-orchestrator`.
- [ ] **Step 2:** For each tool, with the person's OK: install from the local repo path, open one interactive chat and one headless run with `AGENT_ORCHESTRATOR_ROLE=worker`, record whether the keyword arrives (expected: chat yes, worker no) and whether the title is «Orquestador» (Claude Code, OpenCode, pi).
- [ ] **Step 3:** For each tool, probe a pre-command hook that denies `git push origin main` and record the exact deny format.
- [ ] **Step 4:** Uninstall every probe; confirm each tool's config is back as before (`git diff --no-index` against a copy taken before Step 2).
- [ ] **Step 5:** Commit `PACKAGING.md`, the manifests and marketplaces (probe hooks removed): `feat(agent-orchestrator): add plugin manifests and packaging facts`.

If a tool cannot install from a local path, record it and stop to ask the person before going on.

### Task 2: CLI skeleton, state paths and test wiring

**Files:**
- Create: `plugins/agent-orchestrator/skills/agent-orchestrator/scripts/agent_orchestrator.py`
- Create: `plugins/agent-orchestrator/skills/agent-orchestrator/scripts/agent_orchestrator_lib/__init__.py`, `paths.py`, `errors.py`
- Create: `tests/agent-orchestrator/conftest.py`, `tests/agent-orchestrator/ao_helpers.py`, `tests/agent-orchestrator/test_cli.py`
- Modify: `pytest.ini` (`pythonpath` += `tests/agent-orchestrator`), `tests/security/guardrails.py` (scan `plugins/*/skills/*` too; `ALLOWED_IMPORTS["agent-orchestrator"]`, `OWN_PACKAGES`, `RESTRICTED_MODULES["subprocess"]` += `agent_orchestrator_lib/proc.py`)

**Interfaces:**
- Produces: `paths.state_home() -> Path` (`~/.agent-orchestrator`, overridden by `AGENT_ORCHESTRATOR_HOME`); `paths.repo_state(repo: Path) -> Path` (`<git common dir>/agent-orchestrator`); `paths.skill_root() -> Path`; `errors.log_error(where: str, exc: BaseException) -> None` (appends to `state_home()/errors.log`, never raises). CLI: `python3 agent_orchestrator.py <subcommand> …`, prints one JSON object (except `session-start` and `guard`, which print the tool's hook format); exit 0 ok, 2 expected refusal `{"ok": false, "error": {"code", "message"}}`, 1 internal error.
- Produces (test helpers): `TempHome` (sets `AGENT_ORCHESTRATOR_HOME`, `HOME` to temp dirs), `make_repo(tmp) -> Path` (git repo with one commit and a fake `origin`), `fake_bin(tmp, name, script) -> Path` (prepends to `PATH`), `run_cli(*args, stdin=None, env=None) -> CompletedProcess`.

- [ ] **Step 1:** Test `test_unknown_subcommand_exits_2` (`run_cli("nope")` → exit 2, JSON `error.code == "unknown_command"`) and `test_repo_state_inside_git_dir` (`repo_state(repo) == repo/".git"/"agent-orchestrator"`; for a worktree it resolves to the main repo's common dir).
- [ ] **Step 2:** Run `python3 -m pytest tests/agent-orchestrator -v` → FAIL (module missing).
- [ ] **Step 3:** Implement `paths.py`, `errors.py`, the argparse dispatcher with an empty subcommand registry.
- [ ] **Step 4:** Run `python3 -m pytest tests/agent-orchestrator tests/security -v` → PASS (guardrails now also scan the plugin).
- [ ] **Step 5:** Commit `feat(agent-orchestrator): add CLI skeleton and test wiring`.

### Task 3: `session-start` — the Orchestrator context, title and worker exclusion

**Files:**
- Create: `agent_orchestrator_lib/session_start.py`, `agent_orchestrator_lib/sessions.py`
- Modify: the five adapters recorded in Task 1 (`hooks/hooks.json` for Claude Code, the Codex hooks file, `opencode/agent-orchestrator.js`, `pi/extensions/agent-orchestrator.ts`, `antigravity/hooks.json`) so each calls `agent_orchestrator.py session-start --tool <tool>`
- Test: `tests/agent-orchestrator/test_session_start.py`

**Interfaces:**
- Consumes: `paths.*`, `errors.log_error`.
- Produces: `session_start.orchestrator_context(cwd: Path) -> str` (content of `<repo>/.agents/agents/agent-orchestrator.md` if it exists, else the bundled template from Task 10; at most 9,000 characters, cut with a note pointing to the file); `session_start.render(tool: str, payload: dict, env: Mapping[str, str], cwd: Path) -> str` (`""` for workers); `sessions.record_start(tool: str, session_id: str | None, cwd: Path) -> Path` (writes `state_home()/sessions/<tool>-<session_id>.json` with `tool`, `session_id`, `cwd`, `started_at` UTC ISO).
- Output per tool: `claude` → `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": <ctx>, "sessionTitle": "Orquestador"}}`; `codex` → same without `sessionTitle`; `antigravity` → `{"injectSteps": [{"systemMessage": {"systemMessage": <ctx>}}]}`; `opencode` and `pi` → `{"context": <ctx>, "title": "Orquestador"}` (their JS/TS adapters push `context` into the system instructions and set the title with `ctx.session.update` / `pi.setSessionName`).
- Context wording: factual statements, not imperative system commands (Claude Code docs warn that command-like text triggers prompt-injection defenses).

- [ ] **Step 1:** Tests: `test_claude_output_has_title_and_context`, `test_codex_output_has_no_title` (keys exactly `hookEventName`, `additionalContext`), `test_antigravity_inject_steps`, `test_opencode_pi_json`, `test_worker_env_prints_nothing` (all five tools), `test_project_role_file_overrides_template`, `test_context_capped_at_9000_chars`, `test_bad_stdin_prints_nothing_and_logs` (empty stdin, `"{"`, unknown `--tool` → stdout empty, exit 0, one line in `errors.log`), `test_session_recorded` (session id taken from `session_id` for claude/codex, `conversationId` for antigravity, `--session-id` argument for opencode/pi).
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** Implement; wire the five adapters (worker check also inside the JS/TS adapters before calling the CLI, so a worker costs no process).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): start every hand-opened chat as the Orchestrator`.

### Task 4: `guard` — block push and integration into `main`

**Files:**
- Create: `agent_orchestrator_lib/guard.py`, `agent_orchestrator_lib/proc.py` (the only module allowed to import `subprocess`)
- Modify: adapters: Claude Code `PreToolUse` (matcher `Bash`), Codex pre-tool hook, OpenCode `ctx.tool.hook("execute.before", …)` for the shell tool, pi `tool_call` for `bash`, Antigravity `PreToolUse` (matcher `run_command`), with the deny formats from Task 1
- Test: `tests/agent-orchestrator/test_guard.py`

**Interfaces:**
- Produces: `guard.check_command(command: str, cwd: Path) -> Verdict` with `Verdict(allowed: bool, reason: str)`; `guard.render(tool: str, verdict: Verdict) -> str`; `proc.run(argv: list[str], cwd: Path, env: Mapping[str, str] | None = None, timeout: float = 30) -> CompletedProcess` (argv list only, never `shell=True`).
- Rules: split the command on `;`, `&&`, `||`, `|` and newlines with `shlex`; for each `git` (also `git -C <dir>`) and `gh` invocation: deny `git push` whose refspec destination is `main` or `refs/heads/main` (with or without `+`, `HEAD:`, `--force`), `--all` or `--mirror`, or no refspec while the current branch (`git -C <dir> rev-parse --abbrev-ref HEAD`) is `main`; deny `git merge` / `git rebase` / `git commit` while the current branch is `main`; deny `gh pr merge` and `gh api` calls whose path ends in `/merge` or `/merges`. Everything else allowed. On parse error: allow and log (never break the session).

- [ ] **Step 1:** Tests (parametrized table): denied — every variant in Review Focus item 2, `git commit -m x` on `main`, `gh pr merge 12 --squash`, `gh api -X PUT repos/o/r/pulls/12/merge`; allowed — `git push -u origin feat/8-agent`, `git merge agent/8-3` on `feat/8-agent`, `git status`, `echo "git push origin main"` (quoted text is not a command), `gh pr create`. Plus `test_render_per_tool` against the Task 1 formats and `test_parse_error_allows_and_logs`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement and wire the five adapters.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): block push and integration into main`.

### Task 5: `check` and `init` — requirements and project templates

**Files:**
- Create: `agent_orchestrator_lib/checks.py`, `agent_orchestrator_lib/init_project.py`
- Test: `tests/agent-orchestrator/test_checks.py`, `tests/agent-orchestrator/test_init.py`

**Interfaces:**
- Consumes: `proc.run`, templates from Task 10 (until then, the test uses placeholder files in `skills/agent-orchestrator/templates/`).
- Produces: `checks.check_requirements(repo: Path) -> list[Check]`, `Check(name: str, ok: bool, found: str, needed: str, fix: str)`; names: `git`, `gh`, `gh_auth`, `gh_scope_repo`, `github_remote`, `python`. Minimums: git and gh are reported with the tested versions (2.52.0, 2.98.0) as «probado con», never as a hard failure for a newer one; `python` ≥ 3.9 is hard. `init_project.init(repo: Path) -> InitResult(created: list[Path], kept: list[Path])` copies `templates/agents/*.md` → `.agents/agents/` and `templates/workflows/*.md` → `.agents/workflows/`, never overwriting an existing file.
- CLI: `check` → `{"ok": bool, "checks": [...]}`; `init` → `{"ok": true, "created": [...], "kept": [...]}`.

- [ ] **Step 1:** Tests: `test_all_ok_with_fake_tools` (fake `git`, `gh` printing versions, `gh auth status` with scope `repo`), `test_missing_gh_gives_fix`, `test_no_repo_scope`, `test_non_github_remote`, `test_init_creates_then_keeps` (second run: `created == []`, edited file unchanged).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): add requirement checks and project init`.

### Task 6: `launch` — workers with the 5-slot limit

**Files:**
- Create: `agent_orchestrator_lib/slots.py`, `agent_orchestrator_lib/launcher.py`, `agent_orchestrator_lib/runs.py`
- Create: worker permission files: `plugins/agent-orchestrator/workers/opencode/opencode.json`, `plugins/agent-orchestrator/workers/antigravity-settings.json`, `plugins/agent-orchestrator/pi/extensions/worker-guard.ts`
- Test: `tests/agent-orchestrator/test_slots.py`, `tests/agent-orchestrator/test_launcher.py`

**Interfaces:**
- Consumes: `paths.repo_state`, `proc`.
- Produces: `slots.acquire(dir: Path, run_id: str, pid: int, limit: int = 5) -> bool`, `slots.release(dir: Path, run_id: str) -> None`, `slots.live(dir: Path) -> list[str]` (drops slots whose PID is dead or older than 3 hours); `launcher.build_argv(spec: RunSpec, prompt_file: Path) -> list[str]`; `launcher.launch(spec: RunSpec) -> RunRecord` (detached process, `start_new_session=True`, env adds `AGENT_ORCHESTRATOR_ROLE=worker`, stdout to `repo_state/runs/<run_id>.out`); `runs.load(repo: Path, run_id: str) -> RunRecord`, `runs.finish(...)` written by a small wrapper that waits for the child and records `ended_at`, `exit_code`, the tool's session id.
- `RunSpec(issue: int, task: int | None, role: str, tool: str, model: str, effort: str | None, cwd: Path, prompt_file: Path)`; `RunRecord(run_id, issue, task, role, tool, model, effort, cwd, session_id, pid, started_at, ended_at, exit_code, output_path)`; `run_id = f"{issue}-{task or 0}-{role}-r{n}"`.
- Argv per tool (start from the tested lines in `~/.forge614/orquestador/lanzadores.md`, without person-specific paths): `claude -p --model M --effort E --session-id <uuid> --permission-mode acceptEdits --output-format json --disallowedTools <git write list>`; `codex exec -m M -c model_reasoning_effort=E -s workspace-write --json -o <out>`; `opencode run --standalone --format json -m M` with `OPENCODE_CONFIG_DIR=<plugin>/workers/opencode`; `pi -p --mode json --session-id <uuid> -e <plugin>/pi/extensions/worker-guard.ts --model M`; `agy --mode accept-edits --model M --output-format json --print-timeout 0 --settings <plugin>/workers/antigravity-settings.json --print`. The prompt is passed from the file, never interpolated into a shell string.
- CLI: `launch --issue N --task M --role R --tool T --model X [--effort E] --cwd D --prompt-file F` → `{"ok": true, "run_id": …}` or exit 2 `{"error": {"code": "slots_full", …}}`; `runs --issue N` → list of records.

- [ ] **Step 1:** Tests: `test_sixth_slot_refused`, `test_dead_pid_slot_freed`, `test_old_slot_freed`, `test_argv_per_tool` (exact lists for the five tools), `test_worker_env_marker` (fake tool binary dumps its env), `test_path_with_spaces_and_accents` (cwd `…/mi repo ñ/`), `test_killed_worker_records_unknown_exit` (fake tool killed → `exit_code is None`, slot freed), `test_session_id_captured` (claude/pi from the uuid passed; codex from `--json` thread id; opencode from `sessionID` events; antigravity from `conversation_id`).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; write the three worker permission files (Git write commands denied, no reads outside the repo except `/tmp`).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): launch workers with a five-slot limit`.

### Task 7: `task-start` and `task-merge` — one worktree per subtask

**Files:**
- Create: `agent_orchestrator_lib/worktrees.py`
- Test: `tests/agent-orchestrator/test_worktrees.py`

**Interfaces:**
- Consumes: `proc.run`, `paths.repo_state`.
- Produces: `worktrees.task_start(repo: Path, issue_branch: str, issue: int, task: int) -> Path` (branch `agent/<issue>-<task>` from `issue_branch`, worktree at `<repo parent>/.agent-worktrees/<repo name>/<issue>-<task>`); `worktrees.task_merge(repo: Path, issue_branch: str, issue: int, task: int, message: str) -> str` (commits all changes in the worktree with `message`, merges `agent/<issue>-<task>` into `issue_branch` with `--no-ff`, removes the worktree and the auxiliary branch, returns the merge commit sha); refuses (exit 2, `code: "on_main"`) if `issue_branch` is `main`; refuses `code: "merge_conflict"` leaving everything in place if the merge conflicts.
- CLI: `task-start --issue N --task M --branch B`, `task-merge --issue N --task M --branch B --message "…"`.

- [ ] **Step 1:** Tests: `test_start_creates_worktree_and_branch`, `test_merge_lands_on_issue_branch`, `test_refuses_main`, `test_conflict_leaves_state`, `test_two_parallel_tasks_do_not_mix`, `test_repo_path_with_spaces`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): one worktree per subtask`.

### Task 8: Metrics readers for the five tools

**Files:**
- Create: `agent_orchestrator_lib/metrics/__init__.py`, `model.py`, `claude.py`, `codex.py`, `opencode.py`, `pi.py`, `antigravity.py`
- Create: fixtures under `tests/agent-orchestrator/fixtures/metrics/` (synthetic, same field names as the real files described in the live test memory)
- Test: `tests/agent-orchestrator/test_metrics_readers.py`

**Interfaces:**
- Produces: `model.Usage(input: int | None, output: int | None, cache_read: int | None, cache_write: int | None, reasoning: int | None, cost_usd: float | None)`; `model.Event(ts: datetime, kind: Literal["human", "agent"], model: str | None, usage: Usage | None)`; each reader `read(session_id: str, home: Path, extra: dict) -> list[Event] | None` (`None` = log not found).
- Sources: Claude Code `~/.claude/projects/*/<session>.jsonl` (assistant entries, **deduplicated by `message.id`**; `user` entries that are tool results are not `human`); Codex `~/.codex/sessions/**/rollout-*-<session>.jsonl` (`token_count.info.total_token_usage` is cumulative → per-turn deltas); OpenCode `~/.local/share/opencode/opencode.db` (`session_message` rows `type='assistant'`, JSON `data.tokens`, `data.cost`, `data.time`; opened read-only with `?mode=ro` URI); pi `~/.pi/agent/sessions/**/*_<session>.jsonl` (`message.usage`, `usage.cost.total`); Antigravity: the launcher's JSON output (`usage`, `duration_seconds`) for workers; for an Antigravity Orchestrator the conversation DB is protobuf and is **not** read in phase 1 → `None`.

- [ ] **Step 1:** Tests: one per reader on its fixture with exact token sums; `test_claude_duplicates_counted_once`; `test_codex_cumulative_to_deltas`; `test_opencode_db_read_only`; `test_missing_log_returns_none` (each reader).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): read real usage from the five tools`.

### Task 9: Active time, prices and the issue report

**Files:**
- Create: `agent_orchestrator_lib/timeline.py`, `agent_orchestrator_lib/prices.py`, `agent_orchestrator_lib/report.py`, `agent_orchestrator_lib/issue_window.py`
- Create: `plugins/agent-orchestrator/skills/agent-orchestrator/scripts/prices.json`
- Test: `tests/agent-orchestrator/test_timeline.py`, `test_prices.py`, `test_report.py`

**Interfaces:**
- Consumes: `metrics.*`, `runs.load`, `sessions`.
- Produces: `timeline.turns(events: list[Event]) -> list[tuple[datetime, datetime]]` (a turn runs from a `human` event, or the run start for a worker, to the last `agent` event before the next `human` event; waits for the person are therefore never counted); `timeline.clip(intervals, window) -> list`; `timeline.union(intervals) -> list`; `timeline.seconds(intervals) -> float`; `prices.load(path: Path) -> PriceTable`; `prices.cost(usage: Usage, model: str, table: PriceTable) -> tuple[float | None, Literal["reported", "calculated", "no_price"]]` (reported cost wins); `issue_window.start(repo, issue, tool, session_id)`, `issue_window.finish(repo, issue)` (UTC timestamps in `repo_state/issues/<issue>.json`); `report.render(issue: int, rows: list[AgentRow], totals: Totals) -> str` (Markdown in Spanish).
- `prices.json`: `{"updated": "YYYY-MM-DD", "models": {"<model id>": {"input": …, "output": …, "cache_read": …, "cache_write": …, "per": 1000000, "currency": "USD", "source": "<official URL>"}}}`. Values are taken from each provider's official pricing page on the day of the task, with that URL in `source`; no value without a source. Tests use their own fixture table.
- Report columns: Agente (rol), Herramienta, Modelo, Tarea, Tiempo de trabajo, Entrada, Salida, Caché leída, Caché escrita, Razonamiento, Costo (with «calculado» / «sin precio» / «sin datos»), Vueltas de revisión. Totals: tiempo sumado de los agentes, tiempo de reloj del issue (union), costo total. Footer: «Costo calculado con precios del <updated>; con suscripción equivale a precio de API».
- CLI: `issue-window start|finish --issue N`, `metrics --issue N --out <file.md>` (the Orchestrator posts it with `gh issue comment N --body-file <file.md>`).

- [ ] **Step 1:** Tests: `test_overnight_wait_not_counted` (human at 10:00, agent until 10:20, next human next day 09:00 → 20 min), `test_parallel_union` (two 10-min overlapping workers → 15 min clock, 20 min summed), `test_window_clips_orchestrator`, `test_reported_cost_wins`, `test_calculated_cost`, `test_unknown_model_no_price`, `test_missing_logs_show_sin_datos`, `test_report_snapshot` (exact Markdown for a fixed input).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; fill `prices.json` from official pages (Anthropic, OpenAI, Google; OpenCode and pi report their own cost).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): compute real work time, cost and the issue report`.

### Task 10: Orchestrator prompt, role and workflow templates, SKILL.md

**Files:**
- Create: `plugins/agent-orchestrator/skills/agent-orchestrator/SKILL.md`
- Create: `templates/agents/agent-orchestrator.md`, `agent-code-worker.md`, `agent-code-reviewer.md`, `agent-unit-test-worker.md`, `agent-unit-test-reviewer.md`, `agent-e2e-worker.md`, `agent-e2e-reviewer.md`, `agent-docs-worker.md`, `agent-docs-reviewer.md` (under `skills/agent-orchestrator/`)
- Create: `templates/workflows/agent-flow-quick.md`, `templates/workflows/agent-flow-full.md`
- Test: `tests/agent-orchestrator/test_templates.py`

**Interfaces:**
- Consumes: every CLI subcommand (the Orchestrator prompt tells the agent when to call each one).
- `agent-orchestrator.md` must state, in this order: talking, asking and designing need no issue; executing anything (code, files, config) first requires an existing issue or creating one (`gh issue create`), its branch (`gh issue develop N --name feat/<N>-<slug> --checkout`), `check` passing and `init`; recommend a workflow **at the end of the design**, by complexity, with the reason, and wait for the person's choice; subtasks as real sub-issues (`gh issue create --parent N`); one worker per subtask via `task-start` + `launch`; never more than 5 at once and only independent tasks in parallel; every worker gets its own reviewer, which sees only the sub-issue and the diff; «no pasa» goes back to the worker with the report; tests and docs agents only if the project has them; when done: `task-merge`, push only the issue branch, `gh pr create` with «Closes #N» and no AI attribution, `issue-window finish`, `metrics`, `gh issue comment`, then tell the person «listo para integrar»; never merge.
- Each worker/reviewer template: inputs it receives, what it may and may not do (workers never run Git write commands; reviewers never edit), and the exact report format (`PASA` / `NO PASA` + findings with `archivo:línea`).
- Each workflow: a table of steps (role, tool, model, effort) the person can edit.

- [ ] **Step 1:** Tests: all 11 templates exist; `agent-orchestrator.md` ≤ 9,000 characters and contains the markers `gh issue create --parent`, `task-start`, `launch`, `task-merge`, `metrics`, `Closes #`, `listo para integrar`; every reviewer template contains `PASA` and `NO PASA`; no template contains `Co-Authored-By` or `Generated with`; guardrails pass on the new Markdown.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Write the templates and `SKILL.md` (SKILL.md: when invoked by hand, it loads `agent-orchestrator.md` and lists the CLI subcommands).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `feat(agent-orchestrator): add the Orchestrator prompt, roles and workflows`.

### Task 11: Docs, README and CI

**Files:**
- Create: `docs/agent-orchestrator.md` (Spanish user guide: what it does, the requirements table from the issue, install and uninstall per tool from `PACKAGING.md`, what each tool can and cannot do, metrics, how to add a workflow)
- Modify: `README.md` (English and Spanish tables: new row, plugin install section, note that skills.sh does not activate it), `.github/workflows/test.yml` (step `Run agent-orchestrator tests`: `python3 -m pytest tests/agent-orchestrator -v`)
- Test: `tests/agent-orchestrator/test_docs.py`

- [ ] **Step 1:** Tests: README mentions `agent-orchestrator` in both languages; `docs/agent-orchestrator.md` contains the five tools and the commands from `PACKAGING.md`; the CI workflow runs `tests/agent-orchestrator`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Write the docs and the CI step.
- [ ] **Step 4:** Run `python3 -m pytest -v` (whole repo) → PASS.
- [ ] **Step 5:** Commit `docs(agent-orchestrator): add the user guide, README rows and CI step`.

### Task 12: End-to-end acceptance with the person

Manual, with the person present, one step at a time.

- [ ] **Step 1:** Install the plugin from the local marketplace in each of the five tools (commands from `docs/agent-orchestrator.md`); in Codex, approve the hook in «Hooks need review».
- [ ] **Step 2:** In Orca, open one chat per tool: it introduces itself as the Orchestrator; the tab reads «Orquestador» in Claude Code, OpenCode and pi.
- [ ] **Step 3:** In a throwaway GitHub repo of the person's choice, run one small issue with `agent-flow-quick` and one with `agent-flow-full` (two subtasks in parallel, one review round failing on purpose): check the sub-issues, the PR with «Closes #N», no push to `main`, the metrics comment.
- [ ] **Step 4:** Try `git push origin main` from the Orchestrator in each tool → blocked.
- [ ] **Step 5:** Tick the issue #8 checklist with what passed; anything that failed becomes a new task, not a silent fix.
