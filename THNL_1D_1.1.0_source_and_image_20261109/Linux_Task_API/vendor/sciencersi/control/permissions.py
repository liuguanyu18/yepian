"""Default-deny patch permission policy."""

from __future__ import annotations

from pathlib import Path
import yaml

from sciencersi.domain.patches import HarnessPatch


class PermissionPolicy:
    def __init__(self, allowed_actions: dict[str, list[str]], forbidden_task_splits: list[str]):
        self.allowed_actions = allowed_actions
        self.forbidden_task_splits = set(forbidden_task_splits)

    @classmethod
    def from_file(cls, path: Path) -> "PermissionPolicy":
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(data["allowed_actions"], data.get("forbidden_task_splits", []))

    def validate_patch(self, patch: HarnessPatch) -> None:
        for operation in patch.operations:
            if operation.action not in self.allowed_actions:
                raise PermissionError(f"action is not allowed: {operation.action}")
            allowed_keys = self.allowed_actions[operation.action]
            if allowed_keys and operation.key not in allowed_keys:
                raise PermissionError(f"key is not allowed for {operation.action}: {operation.key}")

    def validate_task_split(self, split: str) -> None:
        if split in self.forbidden_task_splits:
            raise PermissionError(f"task split is not available to RSI: {split}")
