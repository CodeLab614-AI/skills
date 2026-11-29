"""Expected refusals (exit 2) and the error log."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path


class BlockedError(Exception):
    """An expected refusal: shown as {"ok": false, "error": {code, message}}, exit 2."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def log_error(where: str, exc: BaseException) -> None:
    """Append one line to <state home>/errors.log. Never raises."""
    try:
        override = os.environ.get("AGENT_ORCHESTRATOR_HOME")
        home = Path(override) if override else Path.home() / ".agent-orchestrator"
        home.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        text = " ".join(("%s: %s" % (type(exc).__name__, exc)).split())
        with open(str(home / "errors.log"), "a", encoding="utf-8") as fh:
            fh.write("%s %s %s\n" % (stamp, where, text))
    except Exception:  # noqa: BLE001 - logging must never break a hook
        pass
