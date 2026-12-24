"""Append-only resource accounting for accepted and rejected work."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


class ResourceLedger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def record(self, transaction_id: str, status: str, **costs: Any) -> None:
        event = {
            "transaction_id": transaction_id,
            "status": status,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "costs": costs,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, sort_keys=True, default=str) + "\n")

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]
