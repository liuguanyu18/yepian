"""阶段1 harness 主机适配器测试：槽位、哈希、自检、故障点。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml

from app.harness.host import HarnessHostError, SELF_CHECK_TASKS, ThnlHarnessHost
from app.harness.policy import HarnessSlotPolicy

from sciencersi.domain.patches import HarnessPatch


INSTRUCTIONS = (
    "# 模型段\n\n"
    "## 输入契约\n契约三元组必须一致。\n\n"
    "## 工况与约束\n单实例并发为 1。\n\n"
    "## 输出要求\n结论必须可追溯。\n"
)


def build_template(
    root: Path,
    knowledge: tuple[str, ...] = ("alpha", "beta"),
    prompts: tuple[str, ...] = (),
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instructions.md").write_text(INSTRUCTIONS, encoding="utf-8")
    (root / "tool_policy.json").write_text(
        json.dumps({"route": "verified", "validation_required": True}), encoding="utf-8"
    )
    knowledge_dir = root / "knowledge"
    knowledge_dir.mkdir(exist_ok=True)
    for name in knowledge:
        (knowledge_dir / f"{name}.md").write_text(f"# {name}\n内容\n", encoding="utf-8")
    if prompts:
        prompts_dir = root / "prompts" / "instructions"
        prompts_dir.mkdir(parents=True)
        for name in prompts:
            (prompts_dir / f"{name}.md").write_text(f"# {name} 提示词\n内容\n", encoding="utf-8")
    return root


def build_policy(root: Path, required: tuple[str, ...] = ("alpha", "beta")) -> HarnessSlotPolicy:
    path = root / "thnl_harness_permissions.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "allowed_actions": {
                    "replace_instruction": ["instructions"],
                    "add_or_update_knowledge": [],
                    "update_tool_config": ["validation_required", "route"],
                },
                "forbidden_task_splits": ["sealed_test", "wet_lab"],
                "harness_slots": {
                    "required_knowledge": list(required),
                    "required_sections": ["## 输入契约", "## 工况与约束", "## 输出要求"],
                    "max_instruction_chars": 4000,
                    "required_tool_config": {"route": "verified"},
                },
            },
            allow_unicode=True,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return HarnessSlotPolicy.from_file(path)


class HostTestCase(unittest.TestCase):
    def test_prompts_are_part_of_slot_tree_and_hash(self) -> None:
        template = build_template(self.root / "template_prompts", prompts=("task_parser",))
        harness_root = self.root / "root_prompts"
        host = ThnlHarnessHost(harness_root, template, self.policy)
        rendered = host.render()
        self.assertIn("instructions/task_parser.md", rendered["slots"]["prompts"])
        before = rendered["config_hash"]
        prompt = harness_root / "active" / "prompts" / "instructions" / "task_parser.md"
        prompt.write_text(prompt.read_text(encoding="utf-8") + "\n追加覆盖\n", encoding="utf-8")
        self.assertNotEqual(host.render()["config_hash"], before)
        self.assertEqual(host.capabilities()["slots"], ["instructions", "knowledge", "tool_policy", "prompts"])

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.template = build_template(self.root / "template")
        self.policy = build_policy(self.root / "template")
        self.host = ThnlHarnessHost(
            self.root / "runtime",
            self.template,
            self.policy,
            replay_cases={"REPLAY-1": {"case_id": "REPLAY-1", "status": "completed"}},
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def patch(self, patch_id: str, operations: list[dict]) -> HarnessPatch:
        return HarnessPatch.from_dict(
            {
                "patch_id": patch_id,
                "base_version": "H-baseline",
                "failure_hypothesis": "host contract test",
                "operations": operations,
            }
        )

    # ------------------------------------------------------------------ 用例
    def test_initializes_active_slots_from_template(self) -> None:
        capabilities = self.host.capabilities()
        self.assertEqual(
            capabilities["slots"], ["instructions", "knowledge", "tool_policy", "prompts"]
        )
        self.assertEqual(capabilities["required_knowledge"], ["alpha", "beta"])
        self.assertTrue(self.host.healthcheck())
        self.assertEqual(self.host._knowledge_ids(), ["alpha", "beta"])

    def test_stage_activate_changes_hash_and_rollback_restores(self) -> None:
        before = self.host.render()
        snapshot_id = self.host.snapshot()

        patch = self.patch(
            "P1",
            [
                {"action": "replace_instruction", "key": "instructions", "value": INSTRUCTIONS + "\n补充约束。\n"},
                {"action": "add_or_update_knowledge", "key": "gamma", "value": "# gamma\n新增条目\n"},
                {"action": "update_tool_config", "key": "validation_required", "value": True},
            ],
        )
        stage_id = self.host.stage(patch)
        self.host.activate(stage_id)

        after = self.host.render()
        self.assertNotEqual(before["config_hash"], after["config_hash"])
        self.assertIn("gamma", after["slots"]["knowledge"])
        self.assertTrue(self.host.healthcheck())

        self.host.rollback(snapshot_id)
        self.assertEqual(before, self.host.render())
        self.assertTrue(self.host.healthcheck())

    def test_rejects_operation_outside_permission_whitelist(self) -> None:
        with self.assertRaises(HarnessHostError):
            self.host.stage(
                self.patch("P2", [{"action": "replace_instruction", "key": "route", "value": "x"}])
            )
        with self.assertRaises(HarnessHostError):
            self.host.stage(
                self.patch("P3", [{"action": "update_tool_config", "key": "max_concurrency", "value": 4}])
            )

    def test_self_checks_report_slot_defects(self) -> None:
        self.assertTrue(self.host.run_task("SELF-INSTRUCTIONS")["passed"])
        self.assertTrue(self.host.run_task("SELF-KNOWLEDGE")["passed"])
        self.assertTrue(self.host.run_task("SELF-TOOL-POLICY")["passed"])

        knowledge = self.host.active / "knowledge" / "beta.md"
        knowledge.write_text("   \n", encoding="utf-8")
        self.assertFalse(self.host.run_task("SELF-KNOWLEDGE")["passed"])
        self.assertFalse(self.host.healthcheck())

        knowledge.write_text("# beta\n内容\n", encoding="utf-8")
        (self.host.active / "tool_policy.json").write_text(
            json.dumps({"route": "unverified", "validation_required": True}), encoding="utf-8"
        )
        policy_result = self.host.run_task("SELF-TOOL-POLICY")
        self.assertFalse(policy_result["passed"])
        self.assertIn("route", policy_result["detail"]["mismatches"])

    def test_self_check_detects_missing_instruction_section(self) -> None:
        (self.host.active / "instructions.md").write_text("# 模型段\n## 输入契约\n", encoding="utf-8")
        result = self.host.run_task("SELF-INSTRUCTIONS")
        self.assertFalse(result["passed"])
        self.assertEqual(result["detail"]["missing_sections"], ["## 工况与约束", "## 输出要求"])

    def test_sealed_replay_cases_are_guarded_and_unknown_tasks_fail(self) -> None:
        output = self.host.run_task("REPLAY-1")
        self.assertTrue(output["passed"])
        self.assertEqual(output["source"], "sealed_replay")
        with self.assertRaises(PermissionError):
            self.host.run_task("SEALED-1")
        with self.assertRaises(KeyError):
            self.host.run_task("UNKNOWN-1")

    def test_render_is_deterministic(self) -> None:
        self.assertEqual(self.host.render(), self.host.render())
        self.assertEqual(len(self.host.render()["config_hash"]), 64)

    def test_self_check_task_ids_are_stable(self) -> None:
        self.assertEqual(
            SELF_CHECK_TASKS, ("SELF-INSTRUCTIONS", "SELF-KNOWLEDGE", "SELF-TOOL-POLICY")
        )


if __name__ == "__main__":
    unittest.main()
