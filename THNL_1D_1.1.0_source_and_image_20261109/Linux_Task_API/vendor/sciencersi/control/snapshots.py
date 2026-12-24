"""Persistent association between stable versions and their snapshots."""

from __future__ import annotations

import json
import os
from pathlib import Path


class VersionSnapshotRegistry:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({})

    def _read(self) -> dict[str, str]:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict[str, str]) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, self.path)

    def set(self, version_id: str, snapshot_id: str) -> None:
        data = self._read()
        data[version_id] = snapshot_id
        self._write(data)

    def get(self, version_id: str) -> str:
        try:
            return self._read()[version_id]
        except KeyError as error:
            raise KeyError(f"no snapshot for version: {version_id}") from error
