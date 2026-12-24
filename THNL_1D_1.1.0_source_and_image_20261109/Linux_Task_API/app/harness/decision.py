"""守卫感知判定与 harness 事务编排（阶段2 的 M1 / M2 / M3）。

上游 ``TransactionController`` 的判定是 ``passed_count > baseline`` 且守卫全过，
存在三个问题：只比数量不比任务身份、要求严格递增（基线全绿即死锁）、连续量
完全不参与判定。阶段2 不改上游一行代码，改为在本层自行编排事务：

* **M1 动态守卫收紧**：基线中已通过的任务全部注册为守卫，任何一项回退立即拒绝；
* **M2 密封集分层**：基线通过数必须落在 ``[1, N-1]``，全绿或全红都不启动事务；
* **M3 判定权外移**：复用 ``stage → activate → evaluate``，判定用本模块的
  ``decide()``（任务身份 + 指标容差 + 严格改进），不再走 ``submit_patch``。

``GuardAwareController`` 与上游控制器保持同样的对外形态（``submit_patch`` /
``rollback`` / ``active_version`` / ``audit`` / ``versions``），运维脚本与测试
无需改动调用方式。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Callable, Mapping
import uuid

from . import ensure_vendor_path

ensure_vendor_path()

from sciencersi.control.audit import AuditLog  # noqa: E402
from sciencersi.control.ledger import ResourceLedger  # noqa: E402
from sciencersi.control.permissions import PermissionPolicy  # noqa: E402
from sciencersi.control.snapshots import VersionSnapshotRegistry  # noqa: E402
from sciencersi.control.transactions import TransactionResult  # noqa: E402
from sciencersi.domain.patches import HarnessPatch  # noqa: E402
from sciencersi.domain.runs import EvaluationResult  # noqa: E402
from sciencersi.domain.versions import VersionStore  # noqa: E402
from sciencersi.evaluation.base import Evaluator  # noqa: E402
from sciencersi.hosts.base import HostAdapter  # noqa: E402


ACCEPTANCE_RULE = (
    "守卫全过（基线已通过任务全部作为守卫）+ 无任务回退 + 无指标回退 + 至少一项严格改进"
)
DEFAULT_METRIC_DIRECTIONS = {"rounds": "min"}


class HarnessBaselineNotDiscriminating(RuntimeError):
    """基线全绿或全红，密封集不足以支撑判定（M2 拒绝启动事务）。"""

    def __init__(self, message: str, *, passed_count: int, task_count: int):
        super().__init__(message)
        self.passed_count = passed_count
        self.task_count = task_count

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": "baseline_not_discriminating",
            "detail": str(self),
            "passed_count": self.passed_count,
            "task_count": self.task_count,
        }


@dataclass(frozen=True)
class DecisionRules:
    """判定参数：指标容差、指标方向与声明式守卫。"""

    metric_tolerance: float = 0.0
    metric_directions: Mapping[str, str] = field(default_factory=dict)
    declared_guards: tuple[str, ...] = ()

    def direction(self, name: str) -> str:
        raw = str(self.metric_directions.get(name, DEFAULT_METRIC_DIRECTIONS.get(name, "max")))
        return "min" if raw.strip().lower() == "min" else "max"

    def describe(self) -> dict[str, Any]:
        return {
            "acceptance": ACCEPTANCE_RULE,
            "metric_tolerance": self.metric_tolerance,
            "metric_directions": {
                name: self.direction(name)
                for name in sorted(set(self.metric_directions) | set(DEFAULT_METRIC_DIRECTIONS))
            },
            "declared_guards": list(self.declared_guards),
        }


@dataclass(frozen=True)
class Verdict:
    accepted: bool
    reason: str
    baseline_passed: int
    candidate_passed: int
    task_count: int
    guards: tuple[str, ...]
    guards_failed: tuple[str, ...]
    regressions: tuple[str, ...]
    improvements: tuple[str, ...]
    metric_regressions: tuple[str, ...]
    metric_improvements: tuple[str, ...]
    unexpected_tasks: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "reason": self.reason,
            "baseline_passed": self.baseline_passed,
            "candidate_passed": self.candidate_passed,
            "task_count": self.task_count,
            "guards": list(self.guards),
            "guards_failed": list(self.guards_failed),
            "regressions": list(self.regressions),
            "improvements": list(self.improvements),
            "metric_regressions": list(self.metric_regressions),
            "metric_improvements": list(self.metric_improvements),
            "unexpected_tasks": list(self.unexpected_tasks),
        }


def _index(result: EvaluationResult) -> dict[str, Any]:
    return {item.task_id: item for item in result.task_results}


def _metrics(item: Any) -> dict[str, float]:
    output = getattr(item, "output", None)
    if not isinstance(output, dict):
        return {}
    raw = output.get("metrics")
    if not isinstance(raw, dict):
        return {}
    values: dict[str, float] = {}
    for name, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        values[str(name)] = float(value)
    return values


def guard_tasks(baseline: EvaluationResult, declared: tuple[str, ...]) -> tuple[str, ...]:
    """M1：基线已通过的任务全部成为守卫，再并上评估器声明的守卫。"""

    passing = {item.task_id for item in baseline.task_results if item.passed}
    return tuple(sorted(passing | set(declared)))


def assert_discriminating(baseline: EvaluationResult) -> None:
    """M2：基线通过数必须落在 ``[1, N-1]``，否则拒绝启动事务。"""

    task_count = len(baseline.task_results)
    if task_count < 2:
        raise HarnessBaselineNotDiscriminating(
            f"密封集只有 {task_count} 个任务，无法区分基线与候选",
            passed_count=baseline.passed_count,
            task_count=task_count,
        )
    if baseline.passed_count <= 0:
        raise HarnessBaselineNotDiscriminating(
            f"密封集基线通过 0/{task_count}，全红说明样本或环境异常，拒绝启动补丁事务",
            passed_count=baseline.passed_count,
            task_count=task_count,
        )
    if baseline.passed_count >= task_count:
        raise HarnessBaselineNotDiscriminating(
            f"密封集基线通过 {baseline.passed_count}/{task_count}，全绿时不存在严格改进空间，"
            "需先扩充失败样本",
            passed_count=baseline.passed_count,
            task_count=task_count,
        )


def decide(
    baseline: EvaluationResult,
    candidate: EvaluationResult,
    rules: DecisionRules,
) -> Verdict:
    """按任务身份与指标容差判定候选是否被接受。"""

    base_by_id = _index(baseline)
    cand_by_id = _index(candidate)
    baseline_passing = {task_id for task_id, item in base_by_id.items() if item.passed}
    declared = tuple(rules.declared_guards)
    guards = guard_tasks(baseline, declared)

    guards_failed = tuple(
        task_id for task_id in guards if not (task_id in cand_by_id and cand_by_id[task_id].passed)
    )
    regressions = tuple(
        task_id
        for task_id in sorted(baseline_passing)
        if not (task_id in cand_by_id and cand_by_id[task_id].passed)
    )
    improvements = tuple(
        task_id
        for task_id in sorted(cand_by_id)
        if cand_by_id[task_id].passed
        and not (task_id in base_by_id and base_by_id[task_id].passed)
    )
    unexpected = tuple(sorted(set(cand_by_id) - set(base_by_id)))

    tolerance = abs(float(rules.metric_tolerance))
    metric_regressions: list[str] = []
    metric_improvements: list[str] = []
    for task_id in sorted(set(base_by_id) & set(cand_by_id)):
        base_metrics = _metrics(base_by_id[task_id])
        cand_metrics = _metrics(cand_by_id[task_id])
        for name in sorted(set(base_metrics) & set(cand_metrics)):
            base_value = base_metrics[name]
            cand_value = cand_metrics[name]
            delta = cand_value - base_value
            label = f"{task_id}.{name}: {base_value:g}->{cand_value:g}"
            if rules.direction(name) == "min":
                worse, better = delta > tolerance, delta < -tolerance
            else:
                worse, better = delta < -tolerance, delta > tolerance
            if worse:
                metric_regressions.append(label)
            elif better:
                metric_improvements.append(label)

    reasons: list[str] = []
    if guards_failed:
        reasons.append(f"守卫未通过：{', '.join(guards_failed)}")
    if regressions:
        reasons.append(f"任务回退：{', '.join(regressions)}")
    if metric_regressions:
        reasons.append(f"指标回退：{', '.join(metric_regressions)}")
    if unexpected:
        reasons.append(f"出现密封集外任务：{', '.join(unexpected)}")
    # 严格改进只认“任务从失败转为通过”：指标变化只用于发现回退，
    # 否则任何一次无关写入都会让代理指标上升，噪声补丁会被误接受。
    if not reasons and not improvements:
        reasons.append("相对基线没有严格改进")

    accepted = not reasons
    if accepted:
        reason = (
            f"接受：任务改进 {len(improvements)} 项、指标改进 {len(metric_improvements)} 项，"
            "守卫全部通过且无回退"
        )
    else:
        reason = "拒绝：" + "；".join(reasons)

    return Verdict(
        accepted=accepted,
        reason=reason,
        baseline_passed=baseline.passed_count,
        candidate_passed=candidate.passed_count,
        task_count=len(base_by_id),
        guards=guards,
        guards_failed=guards_failed,
        regressions=regressions,
        improvements=improvements,
        metric_regressions=tuple(metric_regressions),
        metric_improvements=tuple(metric_improvements),
        unexpected_tasks=unexpected,
    )


def patch_fingerprint(patch: HarnessPatch) -> str:
    payload = json.dumps(
        {"base_version": patch.base_version, "operations": [item.to_dict() for item in patch.operations]},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class GuardAwareController:
    """与上游控制器同形的事务编排，判定改由 ``decide()`` 负责。"""

    def __init__(
        self,
        host: HostAdapter,
        versions: VersionStore,
        snapshots: VersionSnapshotRegistry,
        permissions: PermissionPolicy,
        evaluator: Evaluator,
        audit: AuditLog,
        ledger: ResourceLedger,
        rules: DecisionRules,
        report_writer: Any = None,
        on_transaction: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.host = host
        self.versions = versions
        self.snapshots = snapshots
        self.permissions = permissions
        self.evaluator = evaluator
        self.audit = audit
        self.ledger = ledger
        self.rules = rules
        self.report_writer = report_writer
        self._on_transaction = on_transaction
        self._baseline_cache: dict[str, EvaluationResult] = {}
        if self.versions.active_version is None:
            snapshot_id = self.host.snapshot()
            version = self.versions.create(None, None, self.host.render()["config_hash"])
            self.snapshots.set(version.version_id, snapshot_id)
            self.audit.append("baseline_created", version_id=version.version_id, snapshot_id=snapshot_id)

    # ------------------------------------------------------------------ 状态
    @property
    def active_version(self) -> str:
        active = self.versions.active_version
        if active is None:
            raise RuntimeError("no active version")
        return active

    def baseline_evaluation(self) -> EvaluationResult:
        """以当前槽位树哈希为键缓存基线，避免候选评估双倍成本（M5）。"""

        key = str(self.host.render()["config_hash"])
        cached = self._baseline_cache.get(key)
        if cached is None:
            cached = self.evaluator.evaluate(self.host)
            self._baseline_cache[key] = cached
        return cached

    def replay(self) -> EvaluationResult:
        return self.evaluator.evaluate(self.host)

    # ------------------------------------------------------------------ 事务
    def submit_patch(self, patch: HarnessPatch, fault_point: str | None = None) -> TransactionResult:
        transaction_id = f"X-{uuid.uuid4().hex[:12]}"
        base_version = self.active_version
        if patch.base_version != base_version:
            return self._reject(
                transaction_id,
                f"base version mismatch: expected {base_version}, got {patch.base_version}",
                "version_mismatch",
            )
        try:
            self.permissions.validate_patch(patch)
        except PermissionError as error:
            return self._reject(transaction_id, str(error), "permission_denied")

        tree_before = str(self.host.render()["config_hash"])
        baseline = self.baseline_evaluation()
        try:
            assert_discriminating(baseline)
        except HarnessBaselineNotDiscriminating as error:
            self.audit.append(
                "transaction_refused",
                transaction_id=transaction_id,
                base_version=base_version,
                reason=str(error),
                passed_count=error.passed_count,
                task_count=error.task_count,
            )
            self.ledger.record(transaction_id, "REFUSED", evaluation_runs=1)
            raise

        snapshot_id = self.host.snapshot()
        self.snapshots.set(base_version, snapshot_id)
        self.audit.append(
            "patch_submitted",
            transaction_id=transaction_id,
            patch_id=patch.patch_id,
            patch_hash=patch.content_hash,
            base_version=base_version,
            snapshot_id=snapshot_id,
            baseline={"passed_count": baseline.passed_count, "task_count": len(baseline.task_results)},
        )

        stage_id = None
        candidate: EvaluationResult | None = None
        try:
            stage_id = self.host.stage(patch)
            self.audit.append("patch_staged", transaction_id=transaction_id, stage_id=stage_id)
            self.host.activate(stage_id, fault_point=fault_point)
            candidate = self.evaluator.evaluate(self.host)
            verdict = decide(baseline, candidate, self.rules)
            if verdict.accepted:
                candidate_snapshot = self.host.snapshot()
                version = self.versions.create(
                    base_version, patch.patch_id, self.host.render()["config_hash"]
                )
                self.snapshots.set(version.version_id, candidate_snapshot)
                self.audit.append(
                    "patch_accepted",
                    transaction_id=transaction_id,
                    version_id=version.version_id,
                    verdict=verdict.to_dict(),
                    evaluation=candidate.to_dict(),
                )
                self.ledger.record(
                    transaction_id,
                    "ACCEPTED",
                    evaluation_runs=2,
                    task_evaluations=len(baseline.task_results) + len(candidate.task_results),
                )
                self._write_report(
                    transaction_id=transaction_id,
                    status="ACCEPTED",
                    patch=patch,
                    baseline=baseline,
                    candidate=candidate,
                    verdict=verdict,
                    tree_before=tree_before,
                    tree_after=str(self.host.render()["config_hash"]),
                    version_before=base_version,
                    version_after=version.version_id,
                )
                self._notify(
                    transaction_id=transaction_id,
                    status="ACCEPTED",
                    patch=patch,
                    version=version.version_id,
                    tree_sha256=str(self.host.render()["config_hash"]),
                )
                return TransactionResult(transaction_id, "ACCEPTED", version.version_id, candidate)

            self.host.rollback(snapshot_id)
            self.versions.set_active(base_version)
            self.audit.append(
                "patch_rejected",
                transaction_id=transaction_id,
                reason=verdict.reason,
                verdict=verdict.to_dict(),
                evaluation=candidate.to_dict(),
            )
            self.ledger.record(
                transaction_id,
                "REJECTED",
                evaluation_runs=2,
                task_evaluations=len(baseline.task_results) + len(candidate.task_results),
            )
            self._write_report(
                transaction_id=transaction_id,
                status="REJECTED",
                patch=patch,
                baseline=baseline,
                candidate=candidate,
                verdict=verdict,
                tree_before=tree_before,
                tree_after=str(self.host.render()["config_hash"]),
                version_before=base_version,
                version_after=base_version,
            )
            self._notify(
                transaction_id=transaction_id,
                status="REJECTED",
                patch=patch,
                version=base_version,
                tree_sha256=str(self.host.render()["config_hash"]),
            )
            return TransactionResult(transaction_id, "REJECTED", base_version, candidate)
        except HarnessBaselineNotDiscriminating:
            raise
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
                self._write_report(
                    transaction_id=transaction_id,
                    status="BLOCKED",
                    patch=patch,
                    baseline=baseline,
                    candidate=candidate,
                    verdict=None,
                    tree_before=tree_before,
                    tree_after=str(self.host.render()["config_hash"]),
                    version_before=base_version,
                    version_after=base_version,
                    error=f"{error}; rollback_error={rollback_error}",
                    fault_point=fault_point,
                )
                self._notify(
                    transaction_id=transaction_id,
                    status="BLOCKED",
                    patch=patch,
                    version=base_version,
                    tree_sha256=str(self.host.render()["config_hash"]),
                )
                return TransactionResult(
                    transaction_id, "BLOCKED", base_version, candidate, str(rollback_error)
                )
            self.audit.append(
                "patch_failed_rolled_back",
                transaction_id=transaction_id,
                stage_id=stage_id,
                error=str(error),
                restored_version=base_version,
            )
            self.ledger.record(transaction_id, "FAILED_ROLLED_BACK", evaluation_runs=1)
            self._write_report(
                transaction_id=transaction_id,
                status="FAILED",
                patch=patch,
                baseline=baseline,
                candidate=candidate,
                verdict=None,
                tree_before=tree_before,
                tree_after=str(self.host.render()["config_hash"]),
                version_before=base_version,
                version_after=base_version,
                error=str(error),
                fault_point=fault_point,
            )
            self._notify(
                transaction_id=transaction_id,
                status="FAILED",
                patch=patch,
                version=base_version,
                tree_sha256=str(self.host.render()["config_hash"]),
            )
            return TransactionResult(transaction_id, "FAILED", base_version, candidate, str(error))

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
        self.ledger.record(f"X-manual-{hashlib.sha256(version_id.encode()).hexdigest()[:8]}", "MANUAL_ROLLBACK", evaluation_runs=0)
        self._notify(
            transaction_id=f"manual-{version_id}",
            status="ROLLED_BACK",
            patch=None,
            version=version_id,
            tree_sha256=str(self.host.render()["config_hash"]),
        )

    # ------------------------------------------------------------------ 内部
    def _reject(self, transaction_id: str, reason: str, error_type: str) -> TransactionResult:
        self.audit.append(
            error_type,
            transaction_id=transaction_id,
            reason=reason,
            active_version=self.active_version,
        )
        self.ledger.record(transaction_id, "REJECTED", evaluation_runs=0)
        return TransactionResult(transaction_id, "REJECTED", self.active_version, error=reason)

    def _write_report(self, **payload: Any) -> None:
        if self.report_writer is None:
            return
        try:
            self.report_writer.write(**payload)
        except Exception as error:  # 报告失败不能影响事务结论
            self.audit.append("report_failed", transaction_id=payload.get("transaction_id"), error=str(error))

    def _notify(self, **event: Any) -> None:
        if self._on_transaction is None:
            return
        try:
            self._on_transaction(event)
        except Exception as error:
            self.audit.append("ledger_hook_failed", error=str(error))
