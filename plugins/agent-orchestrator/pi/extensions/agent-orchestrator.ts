import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
const PROBE = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "probe", "probe.py");
const call = (event: string, payload: any) => { try { return execFileSync("python3", [PROBE, "pi", event], { input: JSON.stringify(payload || {}), encoding: "utf8" }).trim(); } catch { return ""; } };
export default function (pi: ExtensionAPI) {
  let ctxText = "";
  pi.on("session_start", async (event: any, ctx: any) => {
    const out = call("session-start", { reason: event?.reason, hasUI: ctx?.hasUI, mode: ctx?.mode });
    if (out) { const d = JSON.parse(out); ctxText = d.context; pi.setSessionName(d.title); }
  });
  pi.on("before_agent_start", async () => ctxText ? { message: { customType: "agent-orchestrator", content: ctxText, display: false } } : undefined);
  pi.on("tool_call", async (event: any) => {
    const out = call("pre-tool", { tool_name: event?.toolName, tool_input: event?.input });
    if (out) { const d = JSON.parse(out); if (d.deny) return { block: true, reason: d.reason }; }
    return undefined;
  });
}
