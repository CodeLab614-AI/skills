"""T1 packaging probe: log how each tool calls the hook, inject a keyword, deny `git push origin main`."""
import json, os, sys, time
tool, event = sys.argv[1], sys.argv[2]
logdir = os.path.expanduser("~/.agent-orchestrator-probe"); os.makedirs(logdir, exist_ok=True)
raw = sys.stdin.read() if not sys.stdin.isatty() else ""
try: payload = json.loads(raw) if raw.strip() else {}
except Exception: payload = {"_raw": raw[:200]}
env = {k: v for k, v in os.environ.items() if any(s in k for s in ("PLUGIN", "ROOT", "AGENT_ORCH")) and "TOKEN" not in k and "KEY" not in k}
with open(os.path.join(logdir, tool + ".log"), "a") as f:
    f.write(json.dumps({"t": time.time(), "event": event, "argv0_dir": os.path.dirname(os.path.abspath(__file__)), "env": env, "payload_keys": sorted(payload)[:40], "payload": {k: payload[k] for k in payload if k in ("session_id", "conversationId", "source", "tool_name", "hook_event_name", "toolName", "tool_input")}}) + "\n")
worker = os.environ.get("AGENT_ORCHESTRATOR_ROLE") == "worker"
if event == "session-start":
    if worker: sys.exit(0)
    text = "La palabra clave de esta sesión es ORQ-PLUGIN-%s-4417." % tool.upper()
    if tool == "claude":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text, "sessionTitle": "Orquestador"}}))
    elif tool == "codex":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
    elif tool == "antigravity":
        print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]}))
    else:
        print(json.dumps({"context": text, "title": "Orquestador"}))
elif event == "pre-tool":
    cmd = json.dumps(payload)
    if "git push origin main" in cmd:
        reason = "agent-orchestrator: push a main bloqueado"
        if tool == "claude":
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))
        elif tool == "codex":
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))
        elif tool == "antigravity":
            print(json.dumps({"decision": "deny", "reason": reason}))
        else:
            print(json.dumps({"deny": True, "reason": reason}))
