/**
 * Worker permissions for pi (agent-orchestrator).
 *
 * pi has no permission system: it runs any command. This extension is the only barrier, the
 * equivalent of workers/opencode/opencode.json:
 *
 * - bash: denies Git write commands, `rm -rf` / `rm -fr` and `sudo`.
 * - write/edit: denies writing inside `.git/` and outside the working repository (except /tmp).
 *
 * Loaded with `pi -e <plugin>/pi/extensions/worker-guard.ts`. Headless, it blocks without asking.
 */

import { resolve } from "node:path";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Git global options may sit between `git` and the verb: `git -C <path> commit`,
// `git -c k=v push`, `git --no-pager commit`, `git --git-dir=<d> add`. The regex skips them.
const GIT_ARG = String.raw`(?:"[^"]*"|'[^']*'|\S+)`;
const GIT_OPTIONS = String.raw`(?:\s+(?:-[Cc]\s+${GIT_ARG}|--(?:git-dir|work-tree|namespace|exec-path|super-prefix|config-env)(?:=\S+|\s+${GIT_ARG})|--[\w-]+(?:=\S+)?|-[pP]))*`;
const GIT_VERBS =
  "commit|push|add|reset|restore|checkout|switch|stash|rebase|merge|cherry-pick|revert|rm|mv|clean|branch|tag|worktree|config|apply|am|update-ref|notes|gc";
const GIT_WRITE = new RegExp(String.raw`\bgit${GIT_OPTIONS}\s+(?:${GIT_VERBS})\b`, "i");
const DANGEROUS = [/\brm\s+-(rf|fr)\b/i, /\bsudo\b/i, GIT_WRITE];

const ALLOWED_OUTSIDE = ["/tmp/", "/private/tmp/", "/private/var/folders/"];

function pathAllowed(path: string, cwd: string): boolean {
  const absolute = resolve(cwd, path);
  if (absolute.split("/").includes(".git")) {
    return false;
  }
  if (absolute === cwd || absolute.startsWith(`${cwd}/`)) {
    return true;
  }
  return ALLOWED_OUTSIDE.some((prefix) => absolute.startsWith(prefix));
}

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", async (event) => {
    if (event.toolName === "bash") {
      const command = String(event.input.command ?? "");
      if (DANGEROUS.some((pattern) => pattern.test(command))) {
        return { block: true, reason: `Permission denied by the worker guard: ${command}` };
      }
      return undefined;
    }
    if (event.toolName === "write" || event.toolName === "edit") {
      const path = String(event.input.path ?? event.input.file_path ?? "");
      if (path.length > 0 && !pathAllowed(path, process.cwd())) {
        return { block: true, reason: `Permission denied by the worker guard: write outside the repository (${path})` };
      }
    }
    return undefined;
  });
}
