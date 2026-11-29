---
name: agent-orchestrator
description: Turns the current chat into the Orchestrator that works by issue - sub-issues, one worker and one independent reviewer per task, at most 5 agents at once, a pull request ready for the person and real metrics. Use when the person asks for the Orchestrator or invokes /agent-orchestrator by hand; the plugin already starts every hand-opened chat as the Orchestrator.
---

# agent-orchestrator

One way of working with agents: the Orchestrator works by issue, hands each task to a worker, has every result reviewed by someone else, and leaves a pull request ready to integrate. Speak to the person in the language of the conversation. This file is in English.

## When invoked by hand

1. Load the role prompt and follow it: the project's `.agents/agents/agent-orchestrator.md` if it exists, otherwise `templates/agents/agent-orchestrator.md` in this skill.
2. Talking, asking and designing need no issue. Executing anything needs an issue and its branch first. Never work on `main`, never integrate: the person integrates.

## CLI

Run `python3 scripts/agent_orchestrator.py <subcommand>` from this skill folder, with the person's repo as the current directory. Output is JSON; a refusal has an `error.code`.

| Subcommand | What it does |
|---|---|
| `check` | Checks git, gh (session and `repo` scope), the GitHub remote and Python |
| `init` | Copies the role and workflow templates into `.agents/` without overwriting; also installs the git `pre-push` hook that rejects any push to `main` (an existing hook is chained) |
| `task-start --issue N --task M --branch B` | Creates the worktree and auxiliary branch for a subtask, from the issue branch |
| `task-merge --issue N --task M --branch B --message "..."` | Commits the worktree and merges it into the issue branch |
| `launch --issue N --task M --role R --tool T --model X [--effort E] --cwd D --prompt-file F` | Starts a worker (5-slot limit) |
| `runs --issue N` | Lists the runs of an issue |
| `issue-window start\|finish --issue N` | Marks when the Orchestrator starts and ends working on an issue |
| `metrics --issue N --out FILE.md` | Writes the metrics comment from real logs |
| `session-start`, `guard` | Called by the tool hooks: start the Orchestrator and block pushes or merges into `main` |

## Templates

`templates/agents/` holds the nine roles (orchestrator, and a worker and a reviewer each for code, unit tests, E2E and docs). `templates/workflows/` holds `agent-flow-quick` and `agent-flow-full`. `init` copies them into the project; the person may edit them or add more workflows.

## Rules that never change

- Workers never run Git write commands. Reviewers never edit.
- Reviewers answer `PASA` or `NO PASA` with findings as `archivo:línea`, and write «no verificado» for what they could not check.
- Commits and pull requests carry no AI attribution.
- Metrics are never invented: «sin datos», «sin precio» and «no verificado» are valid.
