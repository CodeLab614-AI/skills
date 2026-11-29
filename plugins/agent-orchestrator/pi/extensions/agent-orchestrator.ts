/** agent-orchestrator for pi: starts every hand-opened chat as the Orchestrator. */
import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const isWorker = (): boolean => process.env.AGENT_ORCHESTRATOR_ROLE === "worker";

const HERE = dirname(realpathSync(fileURLToPath(import.meta.url)));
const CLI = join(HERE, "..", "..", "skills", "agent-orchestrator", "scripts", "agent_orchestrator.py");

function sessionStart(sessionId?: string): { context?: string; title?: string } | null {
  try {
    const argv = [CLI, "session-start", "--tool", "pi"];
    if (sessionId) argv.push("--session-id", sessionId);
    const out = execFileSync("python3", argv, {
      encoding: "utf8",
      input: "",
      timeout: 15000,
    }).trim();
    return out ? JSON.parse(out) : null;
  } catch {
    return null;
  }
}

// Pre-command guard: asks the CLI whether a shell command may run. Allows on any failure.
function guardReason(command: string, cwd: string): string | null {
  try {
    const out = execFileSync("python3", [CLI, "guard", "--tool", "pi"], {
      encoding: "utf8",
      input: JSON.stringify({ command, cwd }),
      timeout: 15000,
    }).trim();
    return out ? (JSON.parse(out).reason ?? null) : null;
  } catch {
    return null;
  }
}

export default function (pi: ExtensionAPI) {
  // The guard applies to the Orchestrator and to workers alike.
  pi.on("tool_call", async (event: any) => {
    if (event?.toolName !== "bash") return undefined;
    const command = String(event.input?.command ?? "");
    if (!command) return undefined;
    const reason = guardReason(command, process.cwd());
    return reason ? { block: true, reason } : undefined;
  });
  if (isWorker()) return; // workers cost no process
  let context = "";
  let injected = false; // a custom message stays in the context: inject once per session
  pi.on("session_start", async (event: any, ctx: any) => {
    if (event?.reason && event.reason !== "startup") return;
    let sessionId: string | undefined;
    try {
      sessionId = ctx?.sessionManager?.getSessionId?.();
    } catch {
      sessionId = undefined;
    }
    const result = sessionStart(sessionId);
    if (!result) return;
    context = result.context ?? "";
    if (result.title) pi.setSessionName(result.title);
  });
  pi.on("before_agent_start", async () => {
    if (!context || injected) return undefined;
    injected = true;
    return { message: { customType: "agent-orchestrator", content: context, display: false } };
  });
}
