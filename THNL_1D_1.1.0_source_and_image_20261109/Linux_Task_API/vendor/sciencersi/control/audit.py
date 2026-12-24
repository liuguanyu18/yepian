"""Append-only hash-chained audit events."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any
import uuid


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def _last_hash(self) -> str:
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return json.loads(lines[-1])["event_hash"] if lines else "0" * 64

    def append(self, event_type: str, **payload: Any) -> dict[str, Any]:
        event = {
            "event_id": f"E-{uuid.uuid4().hex[:12]}",
            "event_type": event_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
            "previous_hash": self._last_hash(),
        }
        canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), default=str)
        event["event_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True, default=str) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return event

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]

    def verify(self) -> bool:
        previous = "0" * 64
        for event in self.events():
            claimed = event["event_hash"]
            body = {key: value for key, value in event.items() if key != "event_hash"}
            canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
            if body["previous_hash"] != previous or hashlib.sha256(canonical.encode("utf-8")).hexdigest() != claimed:
                return False
            previous = claimed
        return True
