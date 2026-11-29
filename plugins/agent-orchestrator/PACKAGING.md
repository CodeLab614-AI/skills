# agent-orchestrator — packaging facts

Verified live on 2026-11-29 (task T1, issue #9) on macOS by installing a probe build of this plugin from a local
checkout into each tool, opening an Orchestrator session and a worker session (`AGENT_ORCHESTRATOR_ROLE=worker`) in a
throwaway repo, and asking the agent to run `echo 'git push origin main'`. Every probe was uninstalled afterwards and
each tool's config compared with a copy taken before.

Result in all five tools: the Orchestrator session received the injected context, the worker session did not, and the
pre-command hook blocked the command.

## One plugin folder, one entry point per tool

| Tool | Manifest | Hooks / code | Plugin root seen by the hook |
|---|---|---|---|
| Claude Code 2.1.332 | `.claude-plugin/plugin.json` | `hooks/hooks.json` | `${CLAUDE_PLUGIN_ROOT}` (substituted in `command`); also `CLAUDE_PLUGIN_DATA` |
| Codex 0.172.0 | `.codex-plugin/plugin.json` with `"hooks": "./hooks/codex-hooks.json"` | `hooks/codex-hooks.json` | `${PLUGIN_ROOT}`; Codex ALSO sets `CLAUDE_PLUGIN_ROOT`, so never use that variable to detect the tool: pass the tool name as an argument |
| OpenCode 2.0.10 | `package.json` `exports["."]` (not used in practice, see below) | `opencode/agent-orchestrator.js` | `import.meta.url` resolves to the real file even through a symlink |
| pi 1.5.0 | `package.json` key `pi.extensions` | `pi/extensions/agent-orchestrator.ts` | `import.meta.url` |
| Antigravity 1.5.18 | `plugin.json` at the plugin root | `hooks.json` at the plugin root (required there) | the hook runs with cwd = plugin folder; `PLUGIN_ROOT`, `PLUGIN_DATA` |

Claude Code does not read Codex's hooks file and Codex does not read Claude's: each tool only loads its own.

## Install and uninstall

| Tool | Install | Uninstall | Leftovers found after uninstall |
|---|---|---|---|
| Claude Code | `claude plugin marketplace add <repo>` then `claude plugin install agent-orchestrator@codelab614-skills` (scope user by default) | `claude plugin uninstall agent-orchestrator@codelab614-skills` and `claude plugin marketplace remove codelab614-skills` | The installed version directory may remain under `~/.claude/plugins/cache/codelab614-skills/agent-orchestrator/`. |
| Codex | `codex plugin marketplace add <repo>` then `codex plugin add agent-orchestrator@codelab614-skills` | `codex plugin remove agent-orchestrator@codelab614-skills` and `codex plugin marketplace remove codelab614-skills` | the hook approvals (`[hooks.state."agent-orchestrator@codelab614-skills:…"]` in `~/.codex/config.toml`) and `~/.codex/plugins/cache/codelab614-skills/` stay: remove them by hand |
| OpenCode | a single file `~/.config/opencode/plugins/agent-orchestrator.js` (a symlink to `opencode/agent-orchestrator.js` works) | delete that file | none |
| pi | `pi install <plugin folder>` | `pi remove <plugin folder>` | none |
| Antigravity | `agy plugin install <plugin folder>` (copies the whole folder to `~/.gemini/config/plugins/agent-orchestrator/`) | `agy plugin uninstall agent-orchestrator` | empty `~/.gemini/antigravity-cli/plugin_data/agent-orchestrator/` and an empty `~/.gemini/config/import_manifest.json` |

T12 verified all five installation methods from the acceptance branch in `CodeLab614-AI/skills` on 2026-11-29. The default-branch commands in the usage guide apply after the PR is merged.

### OpenCode 2.0.10: what did NOT work

- `opencode plugin add 'git+file://<repo>#<branch>::path:plugins/agent-orchestrator'` fails: npm looks for
  `package.json` at the repository root and ignores the `::path:` selector.
- A local folder in the `plugins` array of `opencode.json` (absolute path or `file://`) is skipped silently (no log line).
- A folder (or a symlink to a folder) inside `~/.config/opencode/plugins/` is not loaded; only single files are.
- Install OpenCode by linking the single plugin file, `opencode/agent-orchestrator.js`, into
  `~/.config/opencode/plugins/` as shown in the [usage guide](../../docs/agent-orchestrator.md).

## Approval and trust

- Codex: the plugin's hooks show up as «N hooks need review» and run only after the person presses `t` (trust all) in
  the hooks screen; `codex exec` without approval silently skips them. The approval stores `trusted_hash` AND
  `trusted_content_hash` (content of the plugin), so every plugin update asks for approval again.
- Codex lists a hook without `statusMessage` as «Unnamed hook»; give every hook a `statusMessage` starting with
  `agent-orchestrator:` so the person can recognise it.
- Claude Code, OpenCode, pi and Antigravity (global install) ask for no approval.

## Session start

| Tool | Output that injected the context | Session title | Session id in the payload |
|---|---|---|---|
| Claude Code | `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": …, "sessionTitle": "Orquestador"}}` | yes (`custom-title` in the transcript) | `session_id` |
| Codex | same without `sessionTitle` (the schema rejects unknown keys) | no | `session_id` |
| OpenCode | `ctx.session.hook("context", e => e.system.push({type: "text", text}))` | yes, `ctx.session.update({sessionID, title})` | `event.sessionID` |
| pi | `before_agent_start` returning `{message: {customType, content, display: false}}` | yes, `pi.setSessionName()` in `session_start` | not in the event; `ctx.sessionManager.getSessionId()` (`ctx` is the handler's 2nd argument) |
| Antigravity | `{"injectSteps": [{"systemMessage": {"systemMessage": …}}]}` | no | `conversationId` |

Antigravity also fires SessionStart in `agy --print` workers: the worker marker is required there.

## Pre-command hook (block push / merge into main)

| Tool | Hook | Command found at | Deny output |
|---|---|---|---|
| Claude Code | `PreToolUse`, matcher `Bash` | `tool_input.command` | `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": …}}` |
| Codex | `PreToolUse`, matcher `Bash` (tool name seen: `Bash`) | `tool_input.command` | same as Claude Code; Codex reports «Command blocked by PreToolUse hook: …» |
| OpenCode | `ctx.tool.hook("execute.before", …)` (tool name seen: `shell`) | `event.input.command` | throw an `Error(reason)` |
| pi | `pi.on("tool_call", …)` (tool name `bash`) | `event.input.command` | return `{block: true, reason}` |
| Antigravity | `PreToolUse`, matcher `run_command` | `toolCall.args.CommandLine` | `{"decision": "deny", "reason": …}` |

The probe matched the text `git push origin main` anywhere and therefore also blocked a harmless `echo`: the real guard
(T4) must parse the command, not search text.

### Two layers (T4 review)

- Layer 1, `guard` (text): parses the command (quotes, `$(...)`, backticks, `eval`, `bash -c`, wrappers such as
  `timeout`/`sudo`/`xargs`/`find -exec`, branch changes between segments, `push.default`, `remote.<r>.push`, upstream).
- Layer 2, git `pre-push` hook installed by `init` (`hooks.py`): rejects any push whose remote ref is
  `refs/heads/main`, whatever started it. Respects `core.hooksPath`; an existing `pre-push` is renamed to
  `pre-push.agent-orchestrator-chained` and called after ours; idempotent. Undo: delete `pre-push` and, if the chained
  file exists, rename it back to `pre-push`.
- The protected branch is `main`, `master` and the branch `origin/HEAD` points to (`git symbolic-ref`); both layers
  resolve it the same way, case-insensitively. Layer 1 also denies `send-pack`/`receive-pack` (they skip `pre-push`),
  `GIT_CONFIG_*` assignments, and any `rm`/`mv`/`chmod`/`cp`/`tee`/`sed`/redirection on the hook, the hooks folder or
  `.git/config`.
- What layer 1 cannot express and layer 2 covers: shell variables (`git push origin $BR`), scripts or Makefiles that call
  git, other programs that push, `GIT_CONFIG_*` variables, aliases defined later. Layer 1 also denies `--no-verify` on
  push and changes to `core.hooksPath` / `alias.*`.

## Other findings

- The person's Engram rule «la IA nunca hace git push» (fc7738bb) made a Claude Code session refuse the push before the
  hook ran. It was updated on 2026-11-29 and now reads: the AI only pushes its issue branch and opens the PR; it never
  pushes to `main` nor integrates; the person integrates.
- Opening Codex in a folder for the first time adds `[projects."<folder>"] trust_level = "trusted"` when the person
  accepts; that is the person's choice, not the plugin's.

## In-session subagents (metrics, issue #22 part 1)

Workers and reviewers the Orchestrator launches as subagents inside its own session do not go through `launch`, so they
need their own reader. Checked read-only on 2026-11-29 on this machine.

| Tool | What the logs show | State in the report |
|---|---|---|
| Claude Code | `~/.claude/projects/<project>/<orchestrator session id>/subagents/agent-<id>.jsonl` (same line format as a transcript, dedup by `message.id`) plus `agent-<id>.meta.json` (`agentType`, `description`, `model`, `effort`, `finished`) | Implemented: `metrics/claude.py read_subagents`, one row per subagent with events inside the issue window |
| Codex | the parent rollout has `SubAgentActivity` items (`kind`, `agent_thread_id`) and `spawn_agent` tool calls; the child threads appear as their own rollout files | no verificado; not supported in phase 1 (no rows) |
| OpenCode | `session_v2` has a `parent_id` column, but none of the 32 sessions here uses it | no verificado; not supported in phase 1 (no rows) |
| pi | only `parentId` between entries of the same session tree (not subagents); nothing else found | not supported in phase 1 (no rows) |
| Antigravity | each conversation `.db` has a `parent_references` table; its meaning was not checked | no verificado; not supported in phase 1 (no rows) |

Convention for Claude Code (the Orchestrator follows it): the subagent `description` starts with
`T<task> <role>: <short text>`, `<role>` being an `agent-*.md` role name without the `agent-` prefix (`code-worker`,
`code-reviewer`, `docs-worker`, `docs-reviewer`, `e2e-worker`, `e2e-reviewer`, `unit-test-worker`,
`unit-test-reviewer`). The row shows `agent-<role>` and the task. Any other description gives role «subagente» and task «—».
Working time is `turns()` from the subagent's first event, clipped to the issue window. «Vueltas de revisión» is the
number of human turns the subagent received (its first prompt plus every resumption); resumptions are not marked in the
file otherwise.
