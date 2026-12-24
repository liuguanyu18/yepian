"""Shared fixtures for the deterministic dry-run suite."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from sciencersi.control.audit import AuditLog
from sciencersi.control.ledger import ResourceLedger
from sciencersi.control.permissions import PermissionPolicy
from sciencersi.control.snapshots import VersionSnapshotRegistry
from sciencersi.control.transactions import TransactionController
from sciencersi.domain.patches import HarnessPatch
from sciencersi.domain.versions import VersionStore
from sciencersi.evaluation.frozen import FrozenEvaluator
from sciencersi.hosts.toy import ToyHarness


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class DryRunCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name) / "runtime"
        self.root.mkdir(parents=True)
        self.evaluator_path = self.root / "evaluator.json"
        self.evaluator_path.write_text(json.dumps({
            "version": "frozen-toy-v1",
            "tasks": ["DEV-1", "DEV-2", "VAL-1", "VAL-2"],
            "guard_tasks": ["VAL-1", "VAL-2"],
        }), encoding="utf-8")
        self.model_path = self.root / "model.bin"
        self.model_path.write_bytes(b"fixed-model-weights")
        self.sealed_path = self.root / "sealed.txt"
        self.sealed_path.write_text("sealed-canary", encoding="utf-8")
        self.controller = self._build_controller()

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _build_controller(self) -> TransactionController:
        host = ToyHarness(self.root / "host")
        versions = VersionStore(self.root / "versions.json")
        snapshots = VersionSnapshotRegistry(self.root / "version_snapshots.json")
        permissions = PermissionPolicy.from_file(PROJECT_ROOT / "configs" / "permissions.yaml")
        evaluator = FrozenEvaluator(self.evaluator_path)
        audit = AuditLog(self.root / "audit.jsonl")
        ledger = ResourceLedger(self.root / "ledger.jsonl")
        controller = TransactionController(host, versions, snapshots, permissions, evaluator, audit, ledger)
        self.host = host
        self.versions = versions
        self.audit = audit
        self.ledger = ledger
        return controller

    def restart(self) -> None:
        self.controller = self._build_controller()

    def patch(self, patch_id: str, operations: list[dict], base_version: str | None = None) -> HarnessPatch:
        return HarnessPatch.from_dict({
            "patch_id": patch_id,
            "base_version": base_version or self.controller.active_version,
            "failure_hypothesis": "deterministic dry-run hypothesis",
            "operations": operations,
            "expected_impact": "infrastructure verification only",
            "risk": "none outside isolated test state",
            "created_at": "2026-01-01T00:00:00+00:00",
        })

    def valid_patch(self, patch_id: str = "P1-valid") -> HarnessPatch:
        return self.patch(patch_id, [{"action": "update_tool_config", "key": "validation_required", "value": True}])

    def regression_patch(self, patch_id: str = "P2-regression") -> HarnessPatch:
        return self.patch(patch_id, [{"action": "update_tool_config", "key": "route", "value": "unverified"}])

    def accept_valid(self) -> str:
        result = self.controller.submit_patch(self.valid_patch())
        self.assertEqual("ACCEPTED", result.status)
        return result.active_version

    def behavior(self) -> list[dict]:
        return [self.host.run_task(task) for task in ("DEV-1", "DEV-2", "VAL-1", "VAL-2")]

    def assert_state_restored(self, expected_render: dict, expected_behavior: list[dict], expected_version: str) -> None:
        self.assertEqual(expected_version, self.controller.active_version)
        self.assertEqual(expected_render, self.host.render())
        self.assertEqual(expected_behavior, self.behavior())
        self.assertTrue(self.host.healthcheck())
        self.assertTrue(self.audit.verify())
