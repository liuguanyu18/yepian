"""阶段1 harness 接口层测试：开关关闭时响应不变、令牌 fail-closed。"""

from __future__ import annotations

from dataclasses import replace
import unittest
from unittest.mock import patch

import yaml
from fastapi import HTTPException

from app import main


class GovernancePayloadTests(unittest.TestCase):
    def test_switch_off_keeps_governance_payload_unchanged(self) -> None:
        disabled = replace(main.settings, thnl_rsi_enabled=False)
        with patch.object(main, "settings", disabled), patch.object(
            main, "check_evaluator_contract", return_value={"reachable": False}
        ):
            payload = main.governance_status()
        self.assertEqual(sorted(payload), ["evaluator", "ledger", "read_only_targets", "release"])

    def test_switch_on_adds_harness_block(self) -> None:
        enabled = replace(
            main.settings,
            thnl_rsi_enabled=True,
            thnl_rsi_admin_token="token",
        )
        with patch.object(main, "settings", enabled), patch.object(
            main, "check_evaluator_contract", return_value={"reachable": False}
        ), patch.object(
            main.harness_service,
            "status",
            return_value={"enabled": True, "healthy": True},
        ):
            payload = main.governance_status()
        self.assertEqual(payload["harness"], {"enabled": True, "healthy": True})


class HarnessAdminTokenTests(unittest.TestCase):
    def test_disabled_switch_returns_404(self) -> None:
        disabled = replace(main.settings, thnl_rsi_enabled=False)
        with patch.object(main, "settings", disabled):
            with self.assertRaises(HTTPException) as context:
                main._require_rsi_admin(x_thnl_rsi_token=None)
        self.assertEqual(context.exception.status_code, 404)

    def test_missing_token_config_returns_503(self) -> None:
        enabled = replace(main.settings, thnl_rsi_enabled=True, thnl_rsi_admin_token="")
        with patch.object(main, "settings", enabled):
            with self.assertRaises(HTTPException) as context:
                main._require_rsi_admin(x_thnl_rsi_token="anything")
        self.assertEqual(context.exception.status_code, 503)

    def test_wrong_or_absent_token_returns_403(self) -> None:
        enabled = replace(main.settings, thnl_rsi_enabled=True, thnl_rsi_admin_token="expected")
        with patch.object(main, "settings", enabled):
            for token in (None, "", "wrong"):
                with self.subTest(token=token):
                    with self.assertRaises(HTTPException) as context:
                        main._require_rsi_admin(x_thnl_rsi_token=token)
                    self.assertEqual(context.exception.status_code, 403)

    def test_valid_token_passes(self) -> None:
        enabled = replace(main.settings, thnl_rsi_enabled=True, thnl_rsi_admin_token="expected")
        with patch.object(main, "settings", enabled):
            self.assertIsNone(main._require_rsi_admin(x_thnl_rsi_token="expected"))


class HarnessPolicyFileTests(unittest.TestCase):
    def test_repository_policy_is_loadable_and_defaults_deny(self) -> None:
        from app.harness.policy import HarnessSlotPolicy

        policy = HarnessSlotPolicy.from_file(main.settings.thnl_harness_policy)
        self.assertIn("replace_instruction", policy.allowed_actions)
        self.assertFalse(policy.key_allowed("replace_instruction", "route"))
        self.assertTrue(policy.key_allowed("add_or_update_knowledge", "any_doc"))
        self.assertEqual(policy.required_tool_config.get("route"), "verified")
        self.assertIn("sealed_test", policy.forbidden_task_splits)

        permission = policy.permission_policy()
        with self.assertRaises(PermissionError):
            permission.validate_task_split("sealed_test")

    def test_repository_sealed_replay_is_intact(self) -> None:
        from app.harness.replay import load_sealed_replay

        replay = load_sealed_replay(main.settings.thnl_replay_dir)
        self.assertGreaterEqual(replay.describe()["case_count"], 1)
        self.assertTrue(all(case.startswith("REPLAY-") for case in replay.task_ids))

    def test_repository_replay_manifest_declares_all_files(self) -> None:
        manifest = yaml.safe_load(
            (main.settings.thnl_replay_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            sorted(manifest["files"]), ["cases.jsonl", "evaluator.json", "exclusions.jsonl"]
        )


class HarnessReportsApiTests(unittest.TestCase):
    def test_reports_are_hidden_when_switch_off(self) -> None:
        disabled = replace(main.settings, thnl_rsi_enabled=False)
        with patch.object(main.harness_service, "settings", disabled):
            with self.assertRaises(HTTPException) as context:
                main.harness_reports()
            self.assertEqual(context.exception.status_code, 404)

    def test_single_report_is_hidden_when_switch_off(self) -> None:
        disabled = replace(main.settings, thnl_rsi_enabled=False)
        with patch.object(main.harness_service, "settings", disabled):
            with self.assertRaises(HTTPException) as context:
                main.harness_report("X-anything")
            self.assertEqual(context.exception.status_code, 404)


class Stage2SealedSetTests(unittest.TestCase):
    def test_repository_prompt_slots_exist_for_image_p1(self) -> None:
        import json

        template = main.settings.thnl_harness_template_dir
        expected = {
            *(f"instructions/{name}.md" for name in ("task_parser", "initialization", "surrogate", "acquisition")),
            *(f"workflows/{name}.md" for name in ("task_parser", "initialization", "surrogate", "acquisition")),
        }
        present = {
            path.relative_to(template / "prompts").as_posix()
            for path in (template / "prompts").rglob("*.md")
        }
        self.assertEqual(present, expected)
        for name in expected:
            self.assertTrue((template / "prompts" / name).read_text(encoding="utf-8").strip(), name)
        policy = json.loads((template / "tool_policy.json").read_text(encoding="utf-8"))
        self.assertEqual(
            policy["context_policy"],
            {"history_items": 8, "item_chars": 8000, "total_chars": 40000},
        )

    def test_repository_sealed_set_declares_layers_and_target(self) -> None:
        import json

        root = main.settings.thnl_replay_dir
        config = json.loads((root / "evaluator.json").read_text(encoding="utf-8"))
        self.assertIn("TARGET-KNOWLEDGE-GAP", config["tasks"])
        self.assertNotIn("TARGET-KNOWLEDGE-GAP", config["guard_tasks"])
        self.assertEqual(sorted(config["layers"]), ["L1_fingerprint", "L2_contract", "L3_metric"])
        self.assertEqual(config["metric_directions"]["rounds"], "min")
        self.assertEqual(config["repeat"], 3)

    def test_repository_stage2_manifest_keeps_stage1_for_history(self) -> None:
        root = main.settings.thnl_replay_dir
        self.assertTrue((root.parent / "replay_20261224" / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
