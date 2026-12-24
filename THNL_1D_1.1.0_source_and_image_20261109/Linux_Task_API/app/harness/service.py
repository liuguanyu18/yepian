"""Harness 治理服务：装配控制面、执行事务、暴露状态。

装配关系（全部落在 ``THNL_HARNESS_ROOT`` 内，模板与密封集只读）：

``versions.json`` / ``version_snapshots.json`` / ``audit.jsonl`` / ``ledger.jsonl``
由上游 ``VersionStore``、``VersionSnapshotRegistry``、``AuditLog``、
``ResourceLedger`` 维护；``TransactionController`` 负责补丁的
快照 → 暂存 → 激活 → 评估 → 接受或回滚。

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
from .host import SELF_CHECK_TASKS, ThnlHarnessHost
from .policy import HarnessSlotPolicy
from .replay import SealedReplay, SealedReplayError, build_evaluator, load_sealed_replay

ensure_vendor_path()

from sciencersi.control.audit import AuditLog  # noqa: E402
from sciencersi.control.ledger import ResourceLedger  # noqa: E402
from sciencersi.control.snapshots import VersionSnapshotRegistry  # noqa: E402
from sciencersi.control.transactions import TransactionController  # noqa: E402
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
    ):
        self.settings = settings
        self._busy_probe = busy_probe
        self._repeats = repeats
        self._controller: TransactionController | None = None
        self._host: ThnlHarnessHost | None = None
        self._replay: SealedReplay | None = None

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
            "stage": "stage1_read_only_governance",
            "token_configured": self.token_configured,
            "busy": self.is_busy(),
            "paths": {
                "harness_root": str(self.harness_root),
                "template_dir": str(self.template_dir),
                "policy": str(self.policy_path),
                "sealed_replay": str(self.replay_dir),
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
                "active_version": controller.active_version,
                "versions": [asdict(record) for record in controller.versions.history()],
                "version_snapshots": self._snapshots_map(),
                "audit": {"valid": controller.audit.verify(), "event_count": len(audit_events)},
                "ledger": {"event_count": len(controller.ledger.events())},
                "sealed": replay.describe(),
                "acceptance_rule": "所有守卫任务通过，且相对基线至少一项严格改进",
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
            "error": result.error,
            "audit_valid": controller.audit.verify(),
        }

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
        }

    # ------------------------------------------------------------------ 内部
    def _guard_write(self) -> None:
        if not self.enabled:
            raise HarnessDisabled("harness governance is disabled")
        if not self.token_configured:
            raise HarnessMisconfigured("THNL_RSI_ADMIN_TOKEN is not configured")
        if self.is_busy():
            raise HarnessBusy("a THNL task is running; harness transactions require an idle platform")

    def _ensure(self) -> TransactionController:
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
        versions = VersionStore(self.harness_root / "versions.json")
        snapshots = VersionSnapshotRegistry(self.harness_root / "version_snapshots.json")
        audit = AuditLog(self.harness_root / "audit.jsonl")
        ledger = ResourceLedger(self.harness_root / "ledger.jsonl")
        evaluator = build_evaluator(self.replay_dir)

        controller = TransactionController(
            host,
            versions,
            snapshots,
            policy.permission_policy(),
            evaluator,
            audit,
            ledger,
        )
        self._bind_sealed_evidence(controller.audit, replay)
        self._host = host
        self._controller = controller
        return controller

    def _load_policy(self) -> HarnessSlotPolicy:
        return HarnessSlotPolicy.from_file(self.policy_path)

    def _require_host(self) -> ThnlHarnessHost:
        self._ensure()
        assert self._host is not None
        return self._host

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
        )
