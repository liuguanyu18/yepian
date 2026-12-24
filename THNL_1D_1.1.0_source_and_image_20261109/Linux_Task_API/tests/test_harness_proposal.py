"""阶段2 规则模板提案器测试：模板命中、补丁校验与提案库缺失。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.harness.policy import HarnessSlotPolicy
from app.harness.proposal import RuleTemplateProposer

from sciencersi.domain.runs import EvaluationResult, TaskResult


INSTRUCTIONS = "## 输入契约\n契约\n\n## 工况与约束\n并发 1\n\n## 输出要求\n可追溯\n"


def policy(**overrides) -> HarnessSlotPolicy:
    defaults = dict(
        allowed_actions={
            "replace_instruction": ["instructions"],
            "add_or_update_knowledge": [],
            "update_tool_config": ["validation_required", "route"],
        },
        forbidden_task_splits=("sealed_test",),
        required_knowledge=("alpha",),
        required_sections=("## 输入契约", "## 工况与约束", "## 输出要求"),
        max_instruction_chars=4000,
        required_tool_config={"route": "verified"},
    )
    defaults.update(overrides)
    return HarnessSlotPolicy(**defaults)


def evaluation(*results: TaskResult) -> EvaluationResult:
    return EvaluationResult(
        evaluator_version="test",
        task_results=tuple(results),
        passed_count=sum(1 for item in results if item.passed),
        guards_passed=all(item.passed for item in results),
    )


class FakeHost:
    def __init__(self, text: str = INSTRUCTIONS):
        self._text = text

    def instructions_text(self) -> str:
        return self._text


class ProposalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        (self.root / "knowledge").mkdir(parents=True)
        (self.root / "instructions").mkdir(parents=True)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_knowledge_gap_uses_library_and_passes_validation(self) -> None:
        (self.root / "knowledge" / "beta.md").write_text("# beta\n内容\n", encoding="utf-8")
        failure = TaskResult(
            task_id="SELF-KNOWLEDGE",
            passed=False,
            output={"detail": {"missing": ["beta"], "empty": []}},
        )
        proposer = RuleTemplateProposer(FakeHost(), policy(), self.root)
        proposal = proposer.propose("H-1", evaluation(failure))
        self.assertIsNotNone(proposal.patch)
        self.assertEqual(
            proposal.patch["operations"],
            [{"action": "add_or_update_knowledge", "key": "beta", "value": "# beta\n内容\n"}],
        )
        self.assertEqual(proposal.validation["status"], "validated")
        self.assertEqual(proposal.validation["checks"], ["patch_schema", "slot_whitelist", "permission_policy"])
        self.assertEqual(proposal.matched_rules, ("knowledge_from_library",))
        again = proposer.propose("H-1", evaluation(failure))
        self.assertEqual(again.patch["patch_id"], proposal.patch["patch_id"])

    def test_missing_library_yields_no_patch(self) -> None:
        failure = TaskResult(
            task_id="TARGET-KNOWLEDGE-GAP",
            passed=False,
            output={"detail": {"missing": ["bo_stall_diagnostics"]}},
        )
        proposal = RuleTemplateProposer(FakeHost(), policy(), self.root).propose("H-1", evaluation(failure))
        self.assertIsNone(proposal.patch)
        self.assertTrue(any("提案库缺少" in reason for reason in proposal.reasons))
        self.assertEqual(proposal.validation["status"], "no_patch")

    def test_tool_policy_mismatch_restores_required_values(self) -> None:
        failure = TaskResult(
            task_id="SELF-TOOL-POLICY",
            passed=False,
            output={
                "detail": {
                    "mismatches": {
                        "route": {"expected": "verified", "actual": "raw"},
                        "unknown": {"expected": 1, "actual": 2},
                    }
                }
            },
        )
        proposal = RuleTemplateProposer(FakeHost(), policy(), self.root).propose("H-1", evaluation(failure))
        self.assertIsNotNone(proposal.patch)
        self.assertEqual(
            proposal.patch["operations"],
            [{"action": "update_tool_config", "key": "route", "value": "verified"}],
        )
        self.assertTrue(any("不在白名单" in reason for reason in proposal.reasons))

    def test_missing_instruction_section_is_appended_from_library(self) -> None:
        (self.root / "instructions" / "输出要求.md").write_text("## 输出要求\n补充要求\n", encoding="utf-8")
        failure = TaskResult(
            task_id="SELF-INSTRUCTIONS",
            passed=False,
            output={"detail": {"missing_sections": ["## 输出要求"]}},
        )
        proposal = RuleTemplateProposer(FakeHost(), policy(), self.root).propose("H-1", evaluation(failure))
        self.assertIsNotNone(proposal.patch)
        operation = proposal.patch["operations"][0]
        self.assertEqual(operation["action"], "replace_instruction")
        self.assertIn("## 输出要求\n补充要求", operation["value"])
        self.assertIn("## 输入契约", operation["value"])

    def test_replay_failure_has_no_template(self) -> None:
        failure = TaskResult(task_id="REPLAY-X", passed=False, output={})
        proposal = RuleTemplateProposer(FakeHost(), policy(), self.root).propose("H-1", evaluation(failure))
        self.assertIsNone(proposal.patch)
        self.assertTrue(any("没有对应的规则模板" in reason for reason in proposal.reasons))

    def test_policy_without_action_blocks_generation(self) -> None:
        (self.root / "knowledge" / "beta.md").write_text("# beta\n内容\n", encoding="utf-8")
        failure = TaskResult(
            task_id="SELF-KNOWLEDGE",
            passed=False,
            output={"detail": {"missing": ["beta"]}},
        )
        restricted = policy(allowed_actions={"replace_instruction": ["instructions"]})
        with self.assertRaises(ValueError):
            RuleTemplateProposer(FakeHost(), restricted, self.root).propose("H-1", evaluation(failure))


if __name__ == "__main__":
    unittest.main()
