"""Persistent immutable version history and active-version tracking."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid


@dataclass(frozen=True)
class VersionRecord:
    version_id: str
    parent_id: str | None
    patch_id: str | None
    config_hash: str
    state: str
    created_at: str


class VersionStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"active_version": None, "versions": []})

    def _read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict) -> None:
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, self.path)

    @property
    def active_version(self) -> str | None:
        return self._read()["active_version"]

    def get(self, version_id: str) -> VersionRecord:
        for item in self._read()["versions"]:
            if item["version_id"] == version_id:
                return VersionRecord(**item)
        raise KeyError(f"unknown version: {version_id}")

    def history(self) -> list[VersionRecord]:
        return [VersionRecord(**item) for item in self._read()["versions"]]

    def create(self, parent_id: str | None, patch_id: str | None, config_hash: str) -> VersionRecord:
        data = self._read()
        record = VersionRecord(
            version_id=f"H-{uuid.uuid4().hex[:12]}",
            parent_id=parent_id,
            patch_id=patch_id,
            config_hash=config_hash,
            state="accepted",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        data["versions"].append(asdict(record))
        data["active_version"] = record.version_id
        self._write(data)
        return record

    def set_active(self, version_id: str) -> None:
        self.get(version_id)
        data = self._read()
        data["active_version"] = version_id
        self._write(data)
