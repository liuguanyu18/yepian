"""阶段1 harness 服务测试：接受判据、回滚原子性、密封集与开关行为。"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from app.harness.decision import HarnessBaselineNotDiscriminating
from app.harness.replay import SealedReplayError, load_sealed_replay
from app.harness.service import (
    HarnessBusy,
    HarnessDisabled,
    HarnessMisconfigured,
    HarnessService,
)


INSTRUCTIONS = (
    "# 模型段\n\n"
    "## 输入契约\n契约三元组必须一致。\n\n"
    "## 工况与约束\n单实例并发为 1。\n\n"
    "## 输出要求\n结论必须可追溯。\n"
)
SELF_CHECKS = ["SELF-INSTRUCTIONS", "SELF-KNOWLEDGE", "SELF-TOOL-POLICY"]


@dataclass(frozen=True)
class FakeSettings:
    thnl_rsi_enabled: bool
    thnl_rsi_admin_token: str
    thnl_harness_root: Path
    thnl_harness_template_dir: Path
    thnl_harness_policy: Path
    thnl_replay_dir: Path


def build_sealed(
    root: Path,
    cases: tuple[str, ...] = ("REPLAY-1",),
    targets: tuple[str, ...] = (),
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "cases.jsonl").write_text(
        "".join(
            json.dumps({"case_id": case, "status": "completed", "result_sha256": "0" * 64}) + "\n"
            for case in cases
        ),
        encoding="utf-8",
    )
    (root / "exclusions.jsonl").write_text("", encoding="utf-8")
    task_ids = list(cases) + SELF_CHECKS + list(targets)
    (root / "evaluator.json").write_text(
        json.dumps(
            {
                "version": "test-replay-v2",
                "tasks": task_ids,
                "guard_tasks": list(cases) + SELF_CHECKS,
                "metric_directions": {"knowledge_docs": "max"},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    manifest = {
        "schema": "thnl.sealed-replay.v1",
        "evaluator_version": "test-replay-v2",
        "files": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in ("cases.jsonl", "exclusions.jsonl", "evaluator.json")
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return root


class ServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.template = self.build_template(self.root / "template")
        self.policy_path = self.template / "thnl_harness_permissions.yaml"
        self.replay = build_sealed(
            self.root / "sealed", targets=("TARGET-KNOWLEDGE-GAP",)
        )
        self.settings = FakeSettings(
            thnl_rsi_enabled=True,
            thnl_rsi_admin_token="secret-token",
            thnl_harness_root=self.root / "runtime",
            thnl_harness_template_dir=self.template,
            thnl_harness_policy=self.policy_path,
            thnl_replay_dir=self.replay,
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    # ------------------------------------------------------------------ 构造
    def build_template(self, root: Path, knowledge: tuple[str, ...] = ("alpha", "beta")) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        (root / "instructions.md").write_text(INSTRUCTIONS, encoding="utf-8")
        (root / "tool_policy.json").write_text(
            json.dumps({"route": "verified", "validation_required": True}), encoding="utf-8"
        )
        knowledge_dir = root / "knowledge"
        if knowledge_dir.is_dir():
            for stale in knowledge_dir.glob("*.md"):
                stale.unlink()
        knowledge_dir.mkdir(exist_ok=True)
        for name in knowledge:
            (knowledge_dir / f"{name}.md").write_text(f"# {name}\n内容\n", encoding="utf-8")
        (root / "thnl_harness_permissions.yaml").write_text(
            yaml.safe_dump(
                {
                    "allowed_actions": {
                        "replace_instruction": ["instructions"],
                        "add_or_update_knowledge": [],
                        "update_tool_config": ["validation_required", "route"],
                    },
                    "forbidden_task_splits": ["sealed_test"],
                    "harness_slots": {
                        "required_knowledge": ["alpha", "beta"],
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
        return root

    def service(self, **overrides) -> HarnessService:
        busy = overrides.pop("_busy", None)
        settings = self.settings if not overrides else FakeSettings(**{**self.settings.__dict__, **overrides})
        return HarnessService(settings, busy_probe=(lambda: busy) if busy is not None else None)

    def patch_payload(self, patch_id: str, operations: list[dict], base_version: str) -> dict:
        return {
            "patch_id": patch_id,
            "base_version": base_version,
            "failure_hypothesis": "structured harness gap",
            "operations": operations,
            "expected_impact": "slot completeness only",
            "risk": "none",
        }

    # ------------------------------------------------------------------ 用例
    def test_status_reports_baseline_audit_and_sealed_digest(self) -> None:
        status = self.service().status()
        self.assertTrue(status["enabled"])
        self.assertTrue(status["healthy"])
        self.assertTrue(status["audit"]["valid"])
        self.assertEqual(len(status["versions"]), 1)
        self.assertEqual(status["sealed"]["case_count"], 1)
        self.assertEqual(status["capabilities"]["required_knowledge"], ["alpha", "beta"])

    def test_patch_without_strict_improvement_is_rejected(self) -> None:
        service = self.service()
        active = service.status()["active_version"]
        result = service.submit_patch(
            self.patch_payload(
                "P1",
                [{"action": "add_or_update_knowledge", "key": "gamma", "value": "# gamma\n补充\n"}],
                active,
            )
        )
        self.assertEqual(result["status"], "REJECTED")
        self.assertEqual(result["active_version"], active)
        self.assertTrue(result["audit_valid"])
        self.assertEqual(result["evaluation"]["passed_count"], 4)
        self.assertTrue(result["evaluation"]["guards_passed"])
        self.assertIsNotNone(result["verdict"])
        self.assertFalse(result["verdict"]["accepted"])
        self.assertEqual(result["verdict"]["guards_failed"], [])

    def test_missing_knowledge_is_fixed_by_patch_and_accepted(self) -> None:
        self.build_template(self.template, knowledge=("alpha",))
        service = self.service()
        status = service.status()
        baseline_version = status["active_version"]
        self.assertTrue(service.verify()["host_healthcheck"])

        result = service.submit_patch(
            self.patch_payload(
                "P2",
                [{"action": "add_or_update_knowledge", "key": "beta", "value": "# beta\n补齐条目\n"}],
                baseline_version,
            )
        )
        self.assertEqual(result["status"], "ACCEPTED")
        self.assertNotEqual(result["active_version"], baseline_version)
        self.assertTrue(result["audit_valid"])
        self.assertEqual(result["evaluation"]["passed_count"], 4)
        self.assertTrue(result["evaluation"]["guards_passed"])

    def test_fault_points_roll_back_and_survive_rebuild(self) -> None:
        service = self.service()
        active = service.status()["active_version"]
        for fault_point in ("write", "load", "register"):
            with self.subTest(fault_point=fault_point):
                controller = service._ensure()
                before = self.runtime_render(service)
                result = controller.submit_patch(
                    self.patch_from(
                        self.patch_payload(
                            f"P3-{fault_point}",
                            [{"action": "replace_instruction", "key": "instructions", "value": INSTRUCTIONS + "\n补充。\n"}],
                            active,
                        )
                    ),
                    fault_point=fault_point,
                )
                self.assertEqual(result.status, "FAILED")
                self.assertEqual(service.status()["active_version"], active)
                self.assertEqual(before, self.runtime_render(service))
                self.assertTrue(controller.audit.verify())

                rebuilt = self.service()
                self.assertEqual(before, self.runtime_render(rebuilt))
                self.assertEqual(rebuilt.status()["active_version"], active)

    def test_manual_rollback_restores_previous_version(self) -> None:
        self.build_template(self.template, knowledge=("alpha",))
        service = self.service()
        baseline = service.status()["active_version"]
        accepted = service.submit_patch(
            self.patch_payload(
                "P4",
                [{"action": "add_or_update_knowledge", "key": "beta", "value": "# beta\n补齐\n"}],
                baseline,
            )
        )
        self.assertEqual(accepted["status"], "ACCEPTED")
        render_after_accept = self.runtime_render(service)

        rolled = service.rollback(baseline)
        self.assertEqual(rolled["active_version"], baseline)
        self.assertNotEqual(render_after_accept, self.runtime_render(service))
        self.assertTrue(rolled["audit_valid"])
        with self.assertRaises(ValueError):
            service.rollback("H-unknown")

    def test_sealed_tampering_is_detected(self) -> None:
        (self.replay / "cases.jsonl").write_text(
            json.dumps({"case_id": "REPLAY-9", "status": "completed"}) + "\n", encoding="utf-8"
        )
        with self.assertRaises(SealedReplayError):
            load_sealed_replay(self.replay)
        status = self.service().status()
        self.assertFalse(status["healthy"])
        self.assertIn("modified", status["error"])

    def test_switch_off_keeps_platform_untouched(self) -> None:
        service = self.service(thnl_rsi_enabled=False)
        self.assertEqual(service.status(), {"enabled": False})
        with self.assertRaises(HarnessDisabled):
            service.submit_patch({"patch_id": "P5"})
        with self.assertRaises(HarnessDisabled):
            service.rollback("H-anything")
        self.assertFalse((self.root / "runtime").exists())

    def test_missing_token_is_fail_closed(self) -> None:
        service = self.service(thnl_rsi_admin_token="")
        self.assertFalse(service.status()["token_configured"])
        with self.assertRaises(HarnessMisconfigured):
            service.submit_patch({"patch_id": "P6"})

    def test_busy_platform_rejects_transactions(self) -> None:
        settings = self.settings
        service = HarnessService(settings, busy_probe=lambda: True)
        active = service.status()["active_version"]
        with self.assertRaises(HarnessBusy):
            service.submit_patch(self.patch_payload("P7", [], active))

    def test_invalid_patch_schema_is_rejected_before_staging(self) -> None:
        service = self.service()
        with self.assertRaises(ValueError):
            service.submit_patch({"patch_id": "bad id with space", "base_version": "x", "failure_hypothesis": "h", "operations": []})
        with self.assertRaises(ValueError):
            service.submit_patch({"patch_id": "P8", "base_version": "x", "failure_hypothesis": "h", "operations": [{"action": "replace_instruction", "key": "../escape", "value": "x"}]})

    def test_all_green_baseline_refuses_transaction(self) -> None:
        green = build_sealed(self.root / "sealed_green")
        service = self.service(thnl_replay_dir=green)
        status = service.status()
        self.assertFalse(status["baseline"]["discriminating"])
        with self.assertRaises(HarnessBaselineNotDiscriminating):
            service.submit_patch(
                self.patch_payload(
                    "P9",
                    [{"action": "add_or_update_knowledge", "key": "gamma", "value": "# gamma\n"}],
                    status["active_version"],
                )
            )
        audit_events = service._ensure().audit.events()
        self.assertTrue(any(item.get("event_type") == "transaction_refused" for item in audit_events))
        self.assertTrue(service._ensure().audit.verify())

    def test_guard_regression_is_rejected(self) -> None:
        service = self.service()
        active = service.status()["active_version"]
        broken = INSTRUCTIONS.replace("## 输出要求", "## 备注")
        result = service.submit_patch(
            self.patch_payload(
                "P10",
                [{"action": "replace_instruction", "key": "instructions", "value": broken}],
                active,
            )
        )
        self.assertEqual(result["status"], "REJECTED")
        self.assertEqual(result["active_version"], active)
        self.assertIn("SELF-INSTRUCTIONS", result["verdict"]["guards_failed"])
        self.assertTrue(result["verdict"]["regressions"])
        report = service.report(result["transaction_id"])
        self.assertEqual(report["status"], "REJECTED")
        self.assertEqual(report["verdict"]["guards_failed"], ["SELF-INSTRUCTIONS"])
        self.assertEqual(report["reproduce"]["repeats"], 3)

    def test_target_improvement_is_accepted_and_reported(self) -> None:
        service = self.service()
        active = service.status()["active_version"]
        content = "# BO 停滞诊断\n\n## 诊断步骤\n\n1. 核对契约三元组。\n"
        result = service.submit_patch(
            self.patch_payload(
                "P11",
                [{"action": "add_or_update_knowledge", "key": "bo_stall_diagnostics", "value": content}],
                active,
            )
        )
        self.assertEqual(result["status"], "ACCEPTED")
        self.assertNotEqual(result["active_version"], active)
        self.assertIn("TARGET-KNOWLEDGE-GAP", result["verdict"]["improvements"])
        report = service.report(result["transaction_id"])
        self.assertTrue(report["verdict"]["accepted"])
        self.assertTrue(report["harness"]["tree_changed"])
        self.assertEqual(report["versions"]["after"], result["active_version"])
        self.assertEqual(service.reports()["reports"][0]["transaction_id"], result["transaction_id"])

    def test_proposal_requires_library_and_submits_through_transaction(self) -> None:
        self.build_template(self.template, knowledge=("alpha",))
        service = self.service()
        with self.assertRaises(ValueError):
            service.propose({"submit": True})

        library = self.template / "proposals" / "knowledge"
        library.mkdir(parents=True, exist_ok=True)
        (library / "beta.md").write_text("# beta\n提案库补齐条目\n", encoding="utf-8")
        result = service.propose({"submit": True})
        self.assertEqual(result["proposal"]["validation"]["status"], "validated")
        operations = result["proposal"]["patch"]["operations"]
        self.assertEqual([item["key"] for item in operations], ["beta"])
        self.assertEqual(result["transaction"]["status"], "ACCEPTED")

    def test_transaction_hook_receives_version_facet(self) -> None:
        events: list[dict] = []
        service = HarnessService(self.settings, on_transaction=events.append)
        active = service.status()["active_version"]
        service.submit_patch(
            self.patch_payload(
                "P12",
                [{"action": "add_or_update_knowledge", "key": "bo_stall_diagnostics", "value": "# 诊断\n\n## 诊断步骤\n"}],
                active,
            )
        )
        self.assertTrue(events)
        self.assertEqual(events[-1]["status"], "ACCEPTED")
        self.assertEqual(events[-1]["harness_tree_sha256"], service.fingerprint()["harness_tree_sha256"])

    # ------------------------------------------------------------------ 辅助
    def runtime_render(self, service: HarnessService) -> dict:
        host = service._ensure().host
        return host.render()

    def patch_from(self, payload: dict):
        from sciencersi.domain.patches import HarnessPatch

        return HarnessPatch.from_dict(payload)


if __name__ == "__main__":
    unittest.main()
