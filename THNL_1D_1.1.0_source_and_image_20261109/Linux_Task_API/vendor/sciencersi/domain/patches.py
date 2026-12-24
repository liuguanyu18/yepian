"""Harness patch schema and stable content hashing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any


class PatchValidationError(ValueError):
    """Raised when a patch does not satisfy the structural schema."""


@dataclass(frozen=True)
class PatchOperation:
    action: str
    key: str
    value: Any = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PatchOperation":
        if not isinstance(data, dict):
            raise PatchValidationError("operation must be an object")
        action = data.get("action")
        key = data.get("key")
        if not isinstance(action, str) or not action:
            raise PatchValidationError("operation.action must be a non-empty string")
        if not isinstance(key, str) or not key:
            raise PatchValidationError("operation.key must be a non-empty string")
        if any(fragment in key for fragment in ("/", "\\", "..")):
            raise PatchValidationError("operation.key contains a forbidden path fragment")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            raise PatchValidationError("operation.key contains unsupported characters")
        return cls(action=action, key=key, value=data.get("value"))

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action, "key": self.key, "value": self.value}


@dataclass(frozen=True)
class HarnessPatch:
    patch_id: str
    base_version: str
    failure_hypothesis: str
    operations: tuple[PatchOperation, ...] = field(default_factory=tuple)
    expected_impact: str = ""
    risk: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HarnessPatch":
        if not isinstance(data, dict):
            raise PatchValidationError("patch must be an object")
        required = ("patch_id", "base_version", "failure_hypothesis", "operations")
        missing = [name for name in required if name not in data]
        if missing:
            raise PatchValidationError(f"missing required fields: {', '.join(missing)}")
        for name in ("patch_id", "base_version", "failure_hypothesis"):
            if not isinstance(data[name], str) or not data[name]:
                raise PatchValidationError(f"{name} must be a non-empty string")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", data["patch_id"]):
            raise PatchValidationError("patch_id contains unsupported characters")
        raw_operations = data["operations"]
        if not isinstance(raw_operations, list):
            raise PatchValidationError("operations must be a list")
        operations = tuple(PatchOperation.from_dict(item) for item in raw_operations)
        return cls(
            patch_id=data["patch_id"],
            base_version=data["base_version"],
            failure_hypothesis=data["failure_hypothesis"],
            operations=operations,
            expected_impact=str(data.get("expected_impact", "")),
            risk=str(data.get("risk", "")),
            created_at=str(data.get("created_at", datetime.now(timezone.utc).isoformat())),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "patch_id": self.patch_id,
            "base_version": self.base_version,
            "failure_hypothesis": self.failure_hypothesis,
            "operations": [operation.to_dict() for operation in self.operations],
            "expected_impact": self.expected_impact,
            "risk": self.risk,
            "created_at": self.created_at,
        }

    @property
    def content_hash(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
