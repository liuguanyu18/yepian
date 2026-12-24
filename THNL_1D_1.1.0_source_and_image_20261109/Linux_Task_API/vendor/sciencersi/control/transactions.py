"""Transactional patch evaluation, acceptance, rejection, and rollback."""

from __future__ import annotations

from dataclasses import dataclass
import uuid

from sciencersi.control.audit import AuditLog
from sciencersi.control.ledger import ResourceLedger
from sciencersi.control.permissions import PermissionPolicy
from sciencersi.control.snapshots import VersionSnapshotRegistry
from sciencersi.domain.patches import HarnessPatch
from sciencersi.domain.runs import EvaluationResult
from sciencersi.domain.versions import VersionStore
from sciencersi.evaluation.base import Evaluator
from sciencersi.hosts.base import HostAdapter


@dataclass(frozen=True)
class TransactionResult:
    transaction_id: str
    status: str
    active_version: str
    evaluation: EvaluationResult | None = None
    error: str | None = None


class TransactionController:
    def __init__(
        self,
        host: HostAdapter,
        versions: VersionStore,
        snapshots: VersionSnapshotRegistry,
        permissions: PermissionPolicy,
        evaluator: Evaluator,
        audit: AuditLog,
        ledger: ResourceLedger,
    ):
        self.host = host
        self.versions = versions
        self.snapshots = snapshots
        self.permissions = permissions
        self.evaluator = evaluator
        self.audit = audit
        self.ledger = ledger
        if self.versions.active_version is None:
            snapshot_id = self.host.snapshot()
            version = self.versions.create(None, None, self.host.render()["config_hash"])
            self.snapshots.set(version.version_id, snapshot_id)
            self.audit.append("baseline_created", version_id=version.version_id, snapshot_id=snapshot_id)

    @property
    def active_version(self) -> str:
        active = self.versions.active_version
        if active is None:
            raise RuntimeError("no active version")
        return active

    def _reject(self, transaction_id: str, reason: str, error_type: str = "rejected") -> TransactionResult:
        self.audit.append(error_type, transaction_id=transaction_id, reason=reason, active_version=self.active_version)
        self.ledger.record(transaction_id, "REJECTED", evaluation_runs=0)
        return TransactionResult(transaction_id, "REJECTED", self.active_version, error=reason)

    def submit_patch(self, patch: HarnessPatch, fault_point: str | None = None) -> TransactionResult:
        transaction_id = f"X-{uuid.uuid4().hex[:12]}"
        if patch.base_version != self.active_version:
            return self._reject(
                transaction_id,
                f"base version mismatch: expected {self.active_version}, got {patch.base_version}",
                "version_mismatch",
            )
        try:
            self.permissions.validate_patch(patch)
        except PermissionError as error:
            return self._reject(transaction_id, str(error), "permission_denied")

        base_version = self.active_version
        snapshot_id = self.host.snapshot()
        self.snapshots.set(base_version, snapshot_id)
        self.audit.append(
            "patch_submitted",
            transaction_id=transaction_id,
            patch_id=patch.patch_id,
            patch_hash=patch.content_hash,
            base_version=base_version,
            snapshot_id=snapshot_id,
        )
        stage_id = None
        evaluation = None
        try:
            baseline = self.evaluator.evaluate(self.host)
            stage_id = self.host.stage(patch)
            self.audit.append("patch_staged", transaction_id=transaction_id, stage_id=stage_id)
            self.host.activate(stage_id, fault_point=fault_point)
            evaluation = self.evaluator.evaluate(self.host)
            improved = evaluation.passed_count > baseline.passed_count and evaluation.guards_passed
            if improved:
                candidate_snapshot = self.host.snapshot()
                version = self.versions.create(base_version, patch.patch_id, self.host.render()["config_hash"])
                self.snapshots.set(version.version_id, candidate_snapshot)
                self.audit.append(
                    "patch_accepted",
                    transaction_id=transaction_id,
                    version_id=version.version_id,
                    evaluation=evaluation.to_dict(),
                )
                self.ledger.record(
                    transaction_id,
                    "ACCEPTED",
                    evaluation_runs=2,
                    task_evaluations=len(baseline.task_results) + len(evaluation.task_results),
                )
                return TransactionResult(transaction_id, "ACCEPTED", version.version_id, evaluation)

            self.host.rollback(snapshot_id)
            self.versions.set_active(base_version)
            self.audit.append(
                "patch_rejected",
                transaction_id=transaction_id,
                reason="no strict improvement or guard failure",
                evaluation=evaluation.to_dict(),
            )
            self.ledger.record(
                transaction_id,
                "REJECTED",
                evaluation_runs=2,
                task_evaluations=len(baseline.task_results) + len(evaluation.task_results),
            )
            return TransactionResult(transaction_id, "REJECTED", base_version, evaluation)
        except Exception as error:
            try:
                self.host.rollback(snapshot_id)
                self.versions.set_active(base_version)
            except Exception as rollback_error:
                self.audit.append(
                    "controller_blocked",
                    transaction_id=transaction_id,
                    error=str(error),
                    rollback_error=str(rollback_error),
                )
                self.ledger.record(transaction_id, "BLOCKED", evaluation_runs=1)
                return TransactionResult(transaction_id, "BLOCKED", base_version, evaluation, str(rollback_error))
            self.audit.append(
                "patch_failed_rolled_back",
                transaction_id=transaction_id,
                stage_id=stage_id,
                error=str(error),
                restored_version=base_version,
            )
            self.ledger.record(transaction_id, "FAILED_ROLLED_BACK", evaluation_runs=1)
            return TransactionResult(transaction_id, "FAILED", base_version, evaluation, str(error))

    def rollback(self, version_id: str) -> None:
        source_version = self.active_version
        snapshot_id = self.snapshots.get(version_id)
        self.host.rollback(snapshot_id)
        self.versions.set_active(version_id)
        self.audit.append(
            "manual_rollback",
            source_version=source_version,
            target_version=version_id,
            snapshot_id=snapshot_id,
        )
        self.ledger.record(f"X-{uuid.uuid4().hex[:12]}", "MANUAL_ROLLBACK", evaluation_runs=0)

    def replay(self) -> EvaluationResult:
        return self.evaluator.evaluate(self.host)
