"""规则模板提案器（阶段2）。

提案器只做一件事：把“哪个任务失败、缺什么”翻译成一份 ``HarnessPatch``。
先规则模板、后评估是否引入模型，因此它是完全确定的，不需要调用模型：

===================  ============================================
失败任务             模板
===================  ============================================
SELF-KNOWLEDGE       按缺失条目从 ``proposals/knowledge/<id>.md`` 补齐
TARGET-KNOWLEDGE-GAP 同上（阶段2 的可改进目标）
SELF-INSTRUCTIONS    按缺失小节从 ``proposals/instructions/<小节>.md`` 追加
SELF-TOOL-POLICY     把 ``mismatches`` 里的键改回要求的取值
REPLAY-*             不生成操作（密封指纹层只做证据校验）
===================  ============================================

硬约束：生成的补丁必须先通过 ``HarnessPatch.from_dict`` 与
``PermissionPolicy.validate_patch`` 才会返回；任何一项校验失败直接抛错，
不会进入暂存区。
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from . import ensure_vendor_path
from .policy import HarnessSlotPolicy

ensure_vendor_path()

from sciencersi.domain.patches import HarnessPatch, PatchValidationError  # noqa: E402
from sciencersi.domain.runs import EvaluationResult  # noqa: E402


PROPOSAL_SCHEMA = "thnl.harness.proposal.v1"
KNOWLEDGE_TASKS = ("SELF-KNOWLEDGE", "TARGET-KNOWLEDGE-GAP")


@dataclass(frozen=True)
class Proposal:
    base_version: str
    patch: dict[str, Any] | None
    reasons: tuple[str, ...]
    matched_rules: tuple[str, ...]
    validation: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": PROPOSAL_SCHEMA,
            "base_version": self.base_version,
            "patch": self.patch,
            "reasons": list(self.reasons),
            "matched_rules": list(self.matched_rules),
            "validation": dict(self.validation),
        }


class RuleTemplateProposer:
    def __init__(self, host: Any, policy: HarnessSlotPolicy, proposal_dir: Path):
        self.host = host
        self.policy = policy
        self.proposal_dir = Path(proposal_dir)

    # ------------------------------------------------------------------ 入口
    def propose(self, base_version: str, evaluation: EvaluationResult) -> Proposal:
        operations: list[dict[str, Any]] = []
        reasons: list[str] = []
        rules: list[str] = []
        seen: set[tuple[str, str]] = set()

        for result in evaluation.task_results:
            if result.passed:
                continue
            detail = (result.output or {}).get("detail") or {}
            if result.task_id in KNOWLEDGE_TASKS:
                for knowledge_id in list(detail.get("missing") or []) + list(detail.get("empty") or []):
                    self._append_knowledge(operations, reasons, seen, str(knowledge_id))
                if any(item["action"] == "add_or_update_knowledge" for item in operations):
                    rules.append("knowledge_from_library")
                continue
            if result.task_id == "SELF-INSTRUCTIONS":
                missing = [str(item) for item in (detail.get("missing_sections") or [])]
                if missing:
                    self._append_instruction_sections(operations, reasons, missing)
                    if any(item["action"] == "replace_instruction" for item in operations):
                        rules.append("instruction_sections_from_library")
                continue
            if result.task_id == "SELF-TOOL-POLICY":
                for key, mismatch in sorted((detail.get("mismatches") or {}).items()):
                    if not self.policy.key_allowed("update_tool_config", key):
                        reasons.append(f"工具策略键 {key} 不在白名单，规则模板不改写")
                        continue
                    expected = (mismatch or {}).get("expected")
                    if ("update_tool_config", key) in seen:
                        continue
                    seen.add(("update_tool_config", key))
                    operations.append({"action": "update_tool_config", "key": key, "value": expected})
                if any(item["action"] == "update_tool_config" for item in operations):
                    rules.append("tool_policy_restore")
                continue
            reasons.append(f"{result.task_id} 没有对应的规则模板（密封指纹层需人工或真实重放）")

        if not operations:
            return Proposal(
                base_version=base_version,
                patch=None,
                reasons=tuple(reasons or ["没有可用的规则模板"]),
                matched_rules=tuple(sorted(set(rules))),
                validation={"status": "no_patch", "operations": 0},
            )

        patch = {
            "patch_id": self._patch_id(base_version, operations),
            "base_version": base_version,
            "failure_hypothesis": "；".join(reasons) or "槽位自检失败，按规则模板补齐",
            "operations": operations,
            "expected_impact": "补齐失败任务对应的槽位内容，不改变密封集与评估器",
            "risk": "none",
        }
        validation = self._validate(patch)
        return Proposal(
            base_version=base_version,
            patch=patch,
            reasons=tuple(reasons),
            matched_rules=tuple(sorted(set(rules))),
            validation=validation,
        )

    # ------------------------------------------------------------------ 规则实现
    def _append_knowledge(
        self,
        operations: list[dict[str, Any]],
        reasons: list[str],
        seen: set[tuple[str, str]],
        knowledge_id: str,
    ) -> None:
        if not knowledge_id:
            return
        if ("add_or_update_knowledge", knowledge_id) in seen:
            return
        source = self.proposal_dir / "knowledge" / f"{knowledge_id}.md"
        if not source.is_file():
            reasons.append(f"提案库缺少知识条目 {knowledge_id}（{source} 不存在）")
            return
        content = source.read_text(encoding="utf-8")
        if not content.strip():
            reasons.append(f"提案库知识条目 {knowledge_id} 为空")
            return
        seen.add(("add_or_update_knowledge", knowledge_id))
        operations.append(
            {"action": "add_or_update_knowledge", "key": knowledge_id, "value": content}
        )

    def _append_instruction_sections(
        self,
        operations: list[dict[str, Any]],
        reasons: list[str],
        missing_sections: list[str],
    ) -> None:
        fragments: list[str] = []
        for section in missing_sections:
            source = self.proposal_dir / "instructions" / f"{section.lstrip('# ').strip()}.md"
            if not source.is_file():
                reasons.append(f"提案库缺少指令小节 {section}（{source} 不存在）")
                return
            fragments.append(source.read_text(encoding="utf-8").strip())
        if not fragments:
            return
        current = self.host.instructions_text()
        candidate = current.rstrip() + "\n\n" + "\n\n".join(fragments) + "\n"
        if len(candidate) > self.policy.max_instruction_chars:
            reasons.append(
                f"补齐后指令长度 {len(candidate)} 超过上限 {self.policy.max_instruction_chars}"
            )
            return
        operations.append(
            {"action": "replace_instruction", "key": "instructions", "value": candidate}
        )

    # ------------------------------------------------------------------ 校验
    def _patch_id(self, base_version: str, operations: list[dict[str, Any]]) -> str:
        payload = json.dumps(
            {"base_version": base_version, "operations": operations},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return "P-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]

    def _validate(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            patch = HarnessPatch.from_dict(payload)
        except PatchValidationError as error:
            raise ValueError(f"proposal failed patch validation: {error}") from error
        for operation in patch.operations:
            if not self.policy.key_allowed(operation.action, operation.key):
                raise ValueError(
                    f"proposal writes a slot outside the whitelist: {operation.action}/{operation.key}"
                )
        self.policy.permission_policy().validate_patch(patch)
        return {
            "status": "validated",
            "operations": len(patch.operations),
            "patch_hash": patch.content_hash,
            "checks": ["patch_schema", "slot_whitelist", "permission_policy"],
        }
