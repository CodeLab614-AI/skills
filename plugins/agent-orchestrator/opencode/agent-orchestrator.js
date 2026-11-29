// agent-orchestrator for OpenCode: starts every hand-opened chat as the Orchestrator.
import { execFileSync } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const isWorker = () => process.env.AGENT_ORCHESTRATOR_ROLE === "worker";

// The plugin may be a symlink inside ~/.config/opencode/plugins/: resolve to the real file.
const HERE = dirname(realpathSync(fileURLToPath(import.meta.url)));
const CLI = join(HERE, "..", "skills", "agent-orchestrator", "scripts", "agent_orchestrator.py");

function sessionStart(sessionID) {
  try {
    const args = [CLI, "session-start", "--tool", "opencode"];
    if (sessionID) args.push("--session-id", String(sessionID));
    const out = execFileSync("python3", args, { encoding: "utf8", input: "", timeout: 15000 }).trim();
    return out ? JSON.parse(out) : null;
  } catch {
    return null;
  }
}

// Pre-command guard: asks the CLI whether a shell command may run. Allows on any failure.
function guardReason(tool, command, cwd) {
  try {
    const input = JSON.stringify({ command, cwd });
    const out = execFileSync("python3", [CLI, "guard", "--tool", tool], { encoding: "utf8", input, timeout: 15000 }).trim();
    return out ? JSON.parse(out).reason || null : null;
  } catch {
    return null;
  }
}

export default {
  id: "agent-orchestrator",
  async setup(ctx) {
    // The guard applies to the Orchestrator and to workers alike.
    await ctx.tool.hook("execute.before", async (event) => {
      if (event.tool !== "shell") return;
      const input = event.input || {};
      const command = typeof input.command === "string" ? input.command : "";
      if (!command) return;
      const reason = guardReason("opencode", command, input.workdir || input.cwd || process.cwd());
      if (reason) throw new Error(reason);
    });
    if (isWorker()) return; // workers cost no process
    const started = new Map(); // sessionID -> {context, title} | null
    await ctx.session.hook("context", async (event) => {
      const id = event.sessionID;
      if (!started.has(id)) {
        const result = sessionStart(id);
        started.set(id, result);
        if (result && result.title) {
          try {
            await ctx.session.update({ sessionID: id, title: result.title });
          } catch {
            // the title is a nicety
          }
        }
      }
      const result = started.get(id);
      if (result && result.context) event.system.push({ type: "text", text: result.context });
    });
  },
};
