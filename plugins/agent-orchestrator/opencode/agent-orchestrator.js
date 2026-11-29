import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const PROBE = join(dirname(fileURLToPath(import.meta.url)), "..", "probe", "probe.py");
const call = (event, payload) => { try { return execFileSync("python3", [PROBE, "opencode", event], { input: JSON.stringify(payload || {}), encoding: "utf8" }).trim(); } catch (e) { return ""; } };
export default {
  id: "agent-orchestrator",
  async setup(ctx) {
    if (process.env.AGENT_ORCHESTRATOR_ROLE === "worker") { call("session-start", { worker: true }); return; }
    const started = new Map();
    await ctx.session.hook("context", async (event) => {
      const id = event.sessionID;
      if (!started.has(id)) {
        const out = call("session-start", { session_id: id });
        started.set(id, out ? JSON.parse(out) : null);
        if (out) { try { await ctx.session.update({ sessionID: id, title: JSON.parse(out).title }); } catch (e) {} }
      }
      const s = started.get(id); if (s && s.context) event.system.push({ type: "text", text: s.context });
    });
    try {
      await ctx.tool.hook("execute.before", async (event) => {
        const out = call("pre-tool", { tool_name: event.tool ?? event.name ?? null, tool_input: event.args ?? event.input ?? null, keys: Object.keys(event) });
        if (out) { const d = JSON.parse(out); if (d.deny) throw new Error(d.reason); }
      });
    } catch (e) { call("pre-tool", { hook_error: String(e) }); }
  },
};
