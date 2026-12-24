"""Harness 槽位与权限策略。

``thnl_harness_permissions.yaml`` 是一份配置，同时喂给两处：

1. 上游 ``PermissionPolicy``：``allowed_actions`` + ``forbidden_task_splits``，
   决定补丁能不能进入暂存区（不匹配立即拒绝，不落盘）；
2. 本平台的槽位契约：``harness_slots`` 决定自检任务要求什么，例如必须有
   哪些知识文档、instructions 必须包含哪些小节、长度上限。

把两者写在同一份文件里，避免“权限放行但主机实现不支持”或反过来的错位。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from . import ensure_vendor_path

ensure_vendor_path()

from sciencersi.control.permissions import PermissionPolicy  # noqa: E402

POLICY_SCHEMA = "thnl.harness.permissions.v1"


class HarnessPolicyError(ValueError):
    """权限/槽位策略文件不合法。"""


@dataclass(frozen=True)
class HarnessSlotPolicy:
    allowed_actions: dict[str, list[str]]
    forbidden_task_splits: tuple[str, ...]
    required_knowledge: tuple[str, ...]
    required_sections: tuple[str, ...]
    max_instruction_chars: int
    required_tool_config: dict[str, Any]

    @classmethod
    def from_file(cls, path: Path) -> "HarnessSlotPolicy":
        path = Path(path)
        if not path.is_file():
            raise HarnessPolicyError(f"harness permission policy not found: {path}")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise HarnessPolicyError("harness permission policy must be a mapping")

        actions = data.get("allowed_actions")
        if not isinstance(actions, dict) or not actions:
            raise HarnessPolicyError("allowed_actions must be a non-empty mapping")
        allowed_actions: dict[str, list[str]] = {}
        for action, keys in actions.items():
            if keys is None:
                allowed_actions[str(action)] = []
                continue
            if not isinstance(keys, list):
                raise HarnessPolicyError(f"allowed_actions.{action} must be a list")
            allowed_actions[str(action)] = [str(item) for item in keys]

        slots = data.get("harness_slots") or {}
        if not isinstance(slots, dict):
            raise HarnessPolicyError("harness_slots must be a mapping")

        max_chars = slots.get("max_instruction_chars", 8000)
        if not isinstance(max_chars, int) or max_chars <= 0:
            raise HarnessPolicyError("harness_slots.max_instruction_chars must be a positive integer")

        required_tool_config = slots.get("required_tool_config") or {}
        if not isinstance(required_tool_config, dict):
            raise HarnessPolicyError("harness_slots.required_tool_config must be a mapping")

        return cls(
            allowed_actions=allowed_actions,
            forbidden_task_splits=tuple(str(item) for item in (data.get("forbidden_task_splits") or [])),
            required_knowledge=tuple(str(item) for item in (slots.get("required_knowledge") or [])),
            required_sections=tuple(str(item) for item in (slots.get("required_sections") or [])),
            max_instruction_chars=int(max_chars),
            required_tool_config={str(key): value for key, value in required_tool_config.items()},
        )

    def permission_policy(self) -> PermissionPolicy:
        """构造上游 PermissionPolicy（默认拒绝：未列出的动作/键一律拒绝）。"""

        return PermissionPolicy(dict(self.allowed_actions), list(self.forbidden_task_splits))

    def allowed_keys(self, action: str) -> list[str]:
        return list(self.allowed_actions.get(action, []))

    def key_allowed(self, action: str, key: str) -> bool:
        allowed = self.allowed_actions.get(action)
        if allowed is None:
            return False
        return not allowed or key in allowed

    def describe(self) -> dict[str, Any]:
        return {
            "allowed_actions": {action: list(keys) for action, keys in self.allowed_actions.items()},
            "forbidden_task_splits": list(self.forbidden_task_splits),
            "required_knowledge": list(self.required_knowledge),
            "required_sections": list(self.required_sections),
            "max_instruction_chars": self.max_instruction_chars,
            "required_tool_config": dict(self.required_tool_config),
        }
