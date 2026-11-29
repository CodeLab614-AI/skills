"""Record that a session started, under the state home."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import paths


def record_start(tool: str, session_id: Optional[str], cwd: Path) -> Path:
    """Write <state home>/sessions/<tool>-<session_id>.json and return its path."""
    folder = paths.state_home() / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    safe_tool = re.sub(r"[^A-Za-z0-9_.-]", "_", tool)
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id) if session_id else "unknown-" + uuid.uuid4().hex[:8]
    target = folder / ("%s-%s.json" % (safe_tool, key))
    record = {
        "tool": tool,
        "session_id": session_id,
        "cwd": str(cwd),
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target
