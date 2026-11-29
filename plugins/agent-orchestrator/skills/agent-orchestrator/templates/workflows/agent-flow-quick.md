# Workflow: agent-flow-quick

For a small bug or feature: one worker plus its reviewer. The person may edit the table.

| Step | Role | Tool | Model | Effort |
|---|---|---|---|---|
| 1 | agent-code-worker | claude | sonnet | medium |
| 2 | agent-code-reviewer | codex | gpt-5 | medium |

## Order
1. After the issue, its branch, `check` and `init`, the Orchestrator runs `issue-window start --issue N`, then works with one sub-issue and one worktree from the issue branch (`task-start`).
2. Step 1 delivers the change with a report (failing and passing test lines).
3. Step 2 reviews only the sub-issue and the diff. `NO PASA` returns to step 1 with the report, then step 2 runs again.
4. On `PASA`: `task-merge`, push the issue branch, open the PR, then `issue-window finish`, `metrics`, and tell the person «listo para integrar».

Tool and model names are examples: write the ones installed on this machine. A reviewer should use a different tool or model than its worker when possible.
