from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import BACKEND_DIR

DEFAULT_AUDIT_FILE: Path = BACKEND_DIR / "data" / "audit.jsonl"

_AUDIT_LOCK = threading.Lock()
logger = logging.getLogger("assentri.audit")


def append_event(event_type: str, data: dict[str, Any]) -> None:
    """Append one JSON line to audit.jsonl with a thread lock; log WARNING on failure."""
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event_type,
        "data": data,
    }
    try:
        serialized = json.dumps(entry, default=str)
        audit_path = DEFAULT_AUDIT_FILE
        with _AUDIT_LOCK:
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with audit_path.open("a", encoding="utf-8") as handle:
                handle.write(serialized + "\n")
    except Exception as exc:
        logger.warning("Audit log write failed for event=%r: %s", event_type, exc)
