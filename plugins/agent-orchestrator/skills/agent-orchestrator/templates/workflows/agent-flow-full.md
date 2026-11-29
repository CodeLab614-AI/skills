# Workflow: agent-flow-full

For complete work: sub-issues, a worker and an independent reviewer for each, and tests and docs only where the project has them. The person may edit the table.

| Step | Role | Tool | Model | Effort |
|---|---|---|---|---|
| 1 | agent-code-worker | claude | sonnet | medium |
| 2 | agent-code-reviewer | codex | gpt-5 | medium |
| 3 | agent-unit-test-worker | claude | sonnet | medium |
| 4 | agent-unit-test-reviewer | codex | gpt-5 | medium |
| 5 | agent-e2e-worker | claude | sonnet | medium |
| 6 | agent-e2e-reviewer | codex | gpt-5 | medium |
| 7 | agent-docs-worker | claude | sonnet | low |
| 8 | agent-docs-reviewer | codex | gpt-5 | low |

## Order
1. After the issue, its branch, `check` and `init`, the Orchestrator runs `issue-window start --issue N`. It splits the design into sub-issues (`gh issue create --parent N`) and prepares shared files before launching anything.
2. Per sub-issue: worker, then its reviewer. `NO PASA` returns to the worker with the report; repeat until `PASA`. Independent sub-issues run in parallel, never more than 5 agents at once.
3. Unit tests, E2E tests and documentation (steps 3 to 8) are their own sub-issues, launched after the code sub-issues are merged into the issue branch, each in its own worktree created from the issue branch. Unit and E2E steps only if the project has that kind of tests; docs steps only if the project has documentation to update. Each reviewer sees only its sub-issue and diff.
4. When a block finishes, the worker pair reports to the Orchestrator, which merges it with `task-merge` and comments the status on the sub-issue.
5. At the end: push the issue branch, open the PR with «Closes #N» for the parent issue and every sub-issue, `issue-window finish`, `metrics`, and tell the person «listo para integrar».

Tool and model names are examples: write the ones installed on this machine.
