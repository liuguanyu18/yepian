"""Harness 治理服务：装配控制面、执行事务、暴露状态。

装配关系（全部落在 ``THNL_HARNESS_ROOT`` 内，模板与密封集只读）：

``versions.json`` / ``version_snapshots.json`` / ``audit.jsonl`` / ``ledger.jsonl`` /
``reports/`` 由本模块维护。阶段2 起事务不再走上游 ``submit_patch`` 的通过数比较，
而由 ``GuardAwareController`` 按 M1/M2/M3 规则编排（详见 ``decision.py``）。

三条硬约束：

1. ``THNL_RSI_ENABLED`` 关闭时不做任何文件读写，平台行为与接入前一致；
2. 平台有任务在运行时拒绝任何事务（单实例并发为 1，禁止抢占资源）；
3. 未配置 ``THNL_RSI_ADMIN_TOKEN`` 时拒绝写操作（fail-closed）。
"""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any, Callable

from . import ensure_vendor_path
from .decision import (
    ACCEPTANCE_RULE,
    DecisionRules,
    GuardAwareController,
    HarnessBaselineNotDiscriminating,
    assert_discriminating,
)
from .host import SELF_CHECK_TASKS, TARGET_TASKS, ThnlHarnessHost
from .policy import HarnessSlotPolicy
from .proposal import RuleTemplateProposer
from .replay import (
    SealedReplay,
    SealedReplayError,
    build_evaluator,
    load_evaluator_config,
    load_sealed_replay,
)
from .report import CandidateReportWriter

ensure_vendor_path()

from sciencersi.control.audit import AuditLog  # noqa: E402
from sciencersi.control.ledger import ResourceLedger  # noqa: E402
from sciencersi.control.snapshots import VersionSnapshotRegistry  # noqa: E402
from sciencersi.domain.patches import HarnessPatch, PatchValidationError  # noqa: E402
from sciencersi.domain.versions import VersionStore  # noqa: E402


class HarnessUnavailable(RuntimeError):
    """harness 治理面当前不可用。"""


class HarnessDisabled(HarnessUnavailable):
    """开关关闭。"""


class HarnessBusy(HarnessUnavailable):
    """平台有任务在运行，禁止事务。"""


class HarnessMisconfigured(HarnessUnavailable):
    """缺少管理员令牌或只读资产不完整。"""


class HarnessService:
    def __init__(
        self,
        settings: Any,
        *,
        busy_probe: Callable[[], bool] | None = None,
        repeats: int = 3,
        on_transaction: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.settings = settings
        self._busy_probe = busy_probe
        self._repeats = repeats
        self._on_transaction = on_transaction
        self._controller: GuardAwareController | None = None
        self._host: ThnlHarnessHost | None = None
        self._replay: SealedReplay | None = None
        self._rules: DecisionRules | None = None
        self._reports: CandidateReportWriter | None = None
        self._proposer: RuleTemplateProposer | None = None

    # ------------------------------------------------------------------ 属性
    @property
    def enabled(self) -> bool:
        return bool(getattr(self.settings, "thnl_rsi_enabled", False))

    @property
    def token_configured(self) -> bool:
        return bool(str(getattr(self.settings, "thnl_rsi_admin_token", "") or "").strip())

    @property
    def harness_root(self) -> Path:
        return Path(self.settings.thnl_harness_root)

    @property
    def template_dir(self) -> Path:
        return Path(self.settings.thnl_harness_template_dir)

    @property
    def policy_path(self) -> Path:
        return Path(self.settings.thnl_harness_policy)

    @property
    def replay_dir(self) -> Path:
        return Path(self.settings.thnl_replay_dir)

    @property
    def proposal_dir(self) -> Path:
        return Path(getattr(self.settings, "thnl_harness_proposal_dir", self.template_dir / "proposals"))

    def is_busy(self) -> bool:
        if self._busy_probe is None:
            return False
        try:
            return bool(self._busy_probe())
        except Exception:
            # 探针失败按“忙”处理，避免在有任务运行时误开事务。
            return True

    # ------------------------------------------------------------------ 只读状态
    def status(self) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False}

        payload: dict[str, Any] = {
            "enabled": True,
            "stage": "stage2_guard_aware_governance",
            "token_configured": self.token_configured,
            "busy": self.is_busy(),
            "paths": {
                "harness_root": str(self.harness_root),
                "template_dir": str(self.template_dir),
                "policy": str(self.policy_path),
                "sealed_replay": str(self.replay_dir),
                "proposal_library": str(self.proposal_dir),
                "reports": str(self.harness_root / "reports"),
                "read_only": [str(self.policy_path), str(self.template_dir), str(self.replay_dir)],
            },
        }
        try:
            controller = self._ensure()
            replay = self._require_replay()
        except Exception as error:  # 配置缺失时也要能读出诊断信息
            payload.update({"healthy": False, "error": str(error)})
            return payload

        audit_events = controller.audit.events()
        payload.update(
            {
                "healthy": True,
                "capabilities": self._require_host().capabilities(),
                "decision": self._require_rules().describe(),
                "baseline": self._baseline_summary(),
                "active_version": controller.active_version,
                "versions": [asdict(record) for record in controller.versions.history()],
                "version_snapshots": self._snapshots_map(),
                "audit": {"valid": controller.audit.verify(), "event_count": len(audit_events)},
                "ledger": {"event_count": len(controller.ledger.events())},
                "sealed": replay.describe(),
                "reports": {"count": len(self._require_reports().list(limit=1000))},
                "acceptance_rule": ACCEPTANCE_RULE,
            }
        )
        return payload

    # ------------------------------------------------------------------ 写事务
    def submit_patch(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._guard_write()
        try:
            patch = HarnessPatch.from_dict(payload)
        except PatchValidationError as error:
            raise ValueError(str(error)) from error
        controller = self._ensure()
        result = controller.submit_patch(patch)
        return {
            "transaction_id": result.transaction_id,
            "status": result.status,
            "active_version": result.active_version,
            "patch_id": patch.patch_id,
            "patch_hash": patch.content_hash,
            "evaluation": result.evaluation.to_dict() if result.evaluation else None,
            "verdict": self._verdict_of(result.transaction_id),
            "error": result.error,
            "audit_valid": controller.audit.verify(),
            "report": result.transaction_id,
        }

    def propose(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """规则模板生成提案；``submit=True`` 时立即走同一事务通道。"""

        payload = dict(payload or {})
        self._guard_write()
        controller = self._ensure()
        active = controller.active_version
        base_version = str(payload.get("base_version") or active).strip()
        if base_version != active:
            raise ValueError(f"base version mismatch: expected {active}, got {base_version}")
        baseline = controller.baseline_evaluation()
        assert_discriminating(baseline)
        proposal = self._require_proposer().propose(base_version, baseline)
        result: dict[str, Any] = {
            "proposal": proposal.to_dict(),
            "baseline": {
                "passed_count": baseline.passed_count,
                "task_count": len(baseline.task_results),
                "guards_passed": baseline.guards_passed,
            },
        }
        if bool(payload.get("submit")):
            if proposal.patch is None:
                raise ValueError("no rule template matched the observed failures")
            result["transaction"] = self.submit_patch(proposal.patch)
        return result

    def rollback(self, version_id: str) -> dict[str, Any]:
        self._guard_write()
        controller = self._ensure()
        target = str(version_id or "").strip()
        if not target:
            raise ValueError("version_id is required")
        try:
            source_version = controller.active_version
            controller.rollback(target)
        except KeyError as error:
            raise ValueError(str(error)) from error
        return {
            "status": "ROLLED_BACK",
            "from_version": source_version,
            "active_version": controller.active_version,
            "target_version": target,
            "audit_valid": controller.audit.verify(),
        }

    # ------------------------------------------------------------------ 报告与指纹
    def reports(self, limit: int = 20) -> dict[str, Any]:
        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")
        return {"enabled": True, "reports": self._require_reports().list(limit=limit)}

    def report(self, transaction_id: str) -> dict[str, Any]:
        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")
        try:
            return self._require_reports().load(transaction_id)
        except KeyError as error:
            raise ValueError(str(error)) from error

    def fingerprint(self) -> dict[str, Any] | None:
        """开关开启时给出 harness 版本 facet，供发布指纹与版本账本引用。"""

        if not self.enabled:
            return None
        controller = self._ensure()
        replay = self._require_replay()
        return {
            "harness_version": controller.active_version,
            "harness_tree_sha256": controller.host.render()["config_hash"],
            "sealed_version": replay.version,
            "sealed_digest": replay.digest,
            "decision_model": "guard_aware_v1",
            "stage": "stage2",
        }

    def verify(self) -> dict[str, Any]:
        """哈希链与密封集自检，供运维巡检调用。"""

        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")
        controller = self._ensure()
        replay = self._require_replay()
        return {
            "audit_valid": controller.audit.verify(),
            "active_version": controller.active_version,
            "sealed_digest": replay.digest,
            "sealed_version": replay.version,
            "host_healthcheck": self._require_host().healthcheck(),
            "decision": self._require_rules().describe(),
            "baseline": self._baseline_summary(),
            "report_count": len(self._require_reports().list(limit=1000)),
        }

    # ------------------------------------------------------------------ 内部
    def _guard_write(self) -> None:
        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")
        if not self.token_configured:
            raise HarnessMisconfigured("THNL_RSI_ADMIN_TOKEN is not configured")
        if self.is_busy():
            raise HarnessBusy("a THNL task is running; harness transactions require an idle platform")

    def _ensure(self) -> GuardAwareController:
        if self._controller is not None:
            return self._controller
        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")

        replay = self._require_replay()
        policy = self._load_policy()
        host = ThnlHarnessHost(
            self.harness_root,
            self.template_dir,
            policy,
            replay_cases=replay.cases,
        )
        rules = self._build_rules()
        reports = CandidateReportWriter(
            self.harness_root,
            sealed=replay.describe(),
            repeats=self._repeats,
        )
        controller = GuardAwareController(
            host,
            VersionStore(self.harness_root / "versions.json"),
            VersionSnapshotRegistry(self.harness_root / "version_snapshots.json"),
            policy.permission_policy(),
            build_evaluator(self.replay_dir),
            AuditLog(self.harness_root / "audit.jsonl"),
            ResourceLedger(self.harness_root / "ledger.jsonl"),
            rules,
            report_writer=reports,
            on_transaction=self._record_transaction,
        )
        self._bind_sealed_evidence(controller.audit, replay)
        self._host = host
        self._rules = rules
        self._reports = reports
        self._proposer = RuleTemplateProposer(host, policy, self.proposal_dir)
        self._controller = controller
        return controller

    def _build_rules(self) -> DecisionRules:
        config = load_evaluator_config(self.replay_dir)
        tolerance = getattr(self.settings, "thnl_harness_metric_tolerance", 0.0)
        try:
            tolerance_value = float(tolerance)
        except (TypeError, ValueError):
            tolerance_value = 0.0
        return DecisionRules(
            metric_tolerance=tolerance_value,
            metric_directions=dict(config.get("metric_directions") or {}),
            declared_guards=tuple(str(item) for item in (config.get("guard_tasks") or [])),
        )

    def _record_transaction(self, event: dict[str, Any]) -> None:
        if self._on_transaction is None:
            return
        patch = event.get("patch")
        payload = {
            "transaction_id": event.get("transaction_id"),
            "status": event.get("status"),
            "harness_version": event.get("version"),
            "harness_tree_sha256": event.get("tree_sha256"),
            "patch_id": getattr(patch, "patch_id", None),
            "patch_hash": getattr(patch, "content_hash", None),
        }
        if self._replay is not None:
            payload["sealed_version"] = self._replay.version
            payload["sealed_digest"] = self._replay.digest
        self._on_transaction(payload)

    def _baseline_summary(self) -> dict[str, Any]:
        controller = self._controller
        if controller is None:
            return {}
        try:
            baseline = controller.baseline_evaluation()
        except Exception as error:
            return {"error": str(error)}
        summary: dict[str, Any] = {
            "passed_count": baseline.passed_count,
            "task_count": len(baseline.task_results),
            "guards_passed": baseline.guards_passed,
        }
        try:
            assert_discriminating(baseline)
            summary["discriminating"] = True
        except HarnessBaselineNotDiscriminating as error:
            summary["discriminating"] = False
            summary["reason"] = str(error)
        return summary

    def _verdict_of(self, transaction_id: str) -> dict[str, Any] | None:
        try:
            report = self._require_reports().load(transaction_id)
        except (KeyError, ValueError, OSError):
            return None
        return report.get("verdict")

    def _load_policy(self) -> HarnessSlotPolicy:
        return HarnessSlotPolicy.from_file(self.policy_path)

    def _require_host(self) -> ThnlHarnessHost:
        self._ensure()
        assert self._host is not None
        return self._host

    def _require_rules(self) -> DecisionRules:
        self._ensure()
        assert self._rules is not None
        return self._rules

    def _require_reports(self) -> CandidateReportWriter:
        self._ensure()
        assert self._reports is not None
        return self._reports

    def _require_proposer(self) -> RuleTemplateProposer:
        self._ensure()
        assert self._proposer is not None
        return self._proposer

    def _require_replay(self) -> SealedReplay:
        if self._replay is None:
            self._replay = load_sealed_replay(self.replay_dir)
        return self._replay

    def _snapshots_map(self) -> dict[str, str]:
        path = self.harness_root / "version_snapshots.json"
        if not path.is_file():
            return {}
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def _bind_sealed_evidence(self, audit: AuditLog, replay: SealedReplay) -> None:
        """把本次绑定的密封集指纹写进审计链（同一个摘要只记一次）。"""

        for event in audit.events():
            if event.get("event_type") != "sealed_replay_bound":
                continue
            if (event.get("payload") or {}).get("digest") == replay.digest:
                return
        audit.append(
            "sealed_replay_bound",
            version=replay.version,
            digest=replay.digest,
            case_count=len(replay.cases),
            excluded_count=len(replay.exclusions),
            self_checks=list(SELF_CHECK_TASKS),
            targets=sorted(TARGET_TASKS),
        )
