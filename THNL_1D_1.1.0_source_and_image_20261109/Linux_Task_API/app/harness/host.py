"""THNL Harness 主机适配器。

把 ScienceRSI 的 ``HostAdapter`` 八个抽象方法映射到本平台的 harness 槽位：

===========  ==========================================================
槽位          文件
===========  ==========================================================
instructions  ``active/instructions.md``（模型段的工程约束文本）
knowledge     ``active/knowledge/<id>.md``（可引用的知识条目）
tool_policy   ``active/tool_policy.json``（校验开关与路由标记）
prompts       ``active/prompts/{instructions,workflows}/*.md``（镜像外置提示词，只读面）
===========  ==========================================================

``active/`` 由模板目录 ``THNL/harness/`` 首次初始化产生；此后所有变更都必须
经过 ``stage → activate``，并保留 ``snapshot`` 以便回滚。``run_task`` 只执行
两类确定性任务：密封重放用例（历史结果的冻结快照）与 harness 自检任务，
不会触发 Docker 任务，也不会触碰 Evaluator。
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any
import uuid

from . import ensure_vendor_path
from .policy import HarnessSlotPolicy

ensure_vendor_path()

from sciencersi.domain.patches import HarnessPatch, PatchOperation  # noqa: E402
from sciencersi.hosts.base import HostAdapter  # noqa: E402


INSTRUCTION_FILE = "instructions.md"
TOOL_POLICY_FILE = "tool_policy.json"
KNOWLEDGE_DIR = "knowledge"
PROMPTS_DIR = "prompts"
INSTRUCTION_SLOT_KEY = "instructions"
KNOWLEDGE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
FORBIDDEN_TASK_PREFIXES = ("SEALED-", "WET-LAB-", "WETLAB-")

SELF_CHECK_TASKS = ("SELF-INSTRUCTIONS", "SELF-KNOWLEDGE", "SELF-TOOL-POLICY")
SELF_CHECK_LABELS = {
    "SELF-INSTRUCTIONS": "instructions 槽位完整（非空、未超长、必需小节齐全）",
    "SELF-KNOWLEDGE": "必需知识文档齐全且非空",
    "SELF-TOOL-POLICY": "工具策略满足校验开关与路由要求",
}

# 阶段2 的分层目标：L3 指标层任务，基线可以失败，用于给“严格改进”留出空间。
TARGET_TASKS = {
    "TARGET-KNOWLEDGE-GAP": {
        "knowledge_id": "bo_stall_diagnostics",
        "required_marker": "## 诊断步骤",
        "label": "BO 停滞诊断知识条目可用（阶段2 严格改进目标）",
    }
}
LAYER_SELF = "L2_contract"
LAYER_REPLAY = "L1_fingerprint"
LAYER_TARGET = "L3_metric"


class HarnessHostError(RuntimeError):
    """主机槽位状态不满足契约。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


class ThnlHarnessHost(HostAdapter):
    """文件型 harness 主机：全部状态都在 ``root`` 下，可快照、可回滚。"""

    SLOT_FILES = (INSTRUCTION_FILE, TOOL_POLICY_FILE)

    def __init__(
        self,
        root: Path,
        template_dir: Path,
        slot_policy: HarnessSlotPolicy,
        replay_cases: dict[str, dict[str, Any]] | None = None,
    ):
        self.root = Path(root).resolve()
        self.template_dir = Path(template_dir).resolve()
        self.policy = slot_policy
        self.replay_cases = dict(replay_cases or {})
        self.active = self.root / "active"
        self.staging = self.root / "staging"
        self.snapshots = self.root / "snapshots"
        self.transactions = self.root / "transactions"
        self.recovery = self.root / "recovery"
        for directory in (self.staging, self.snapshots, self.transactions, self.recovery):
            directory.mkdir(parents=True, exist_ok=True)
        if not self.active.is_dir():
            self._initialize_from_template()

    # ------------------------------------------------------------------ 初始化
    def _initialize_from_template(self) -> None:
        missing = [name for name in self.SLOT_FILES if not (self.template_dir / name).is_file()]
        if missing:
            raise HarnessHostError(
                f"harness template is incomplete ({self.template_dir}): missing {', '.join(missing)}"
            )
        self.active.mkdir(parents=True, exist_ok=True)
        for name in self.SLOT_FILES:
            shutil.copy2(self.template_dir / name, self.active / name)
        knowledge_destination = self.active / KNOWLEDGE_DIR
        knowledge_destination.mkdir(parents=True, exist_ok=True)
        knowledge_source = self.template_dir / KNOWLEDGE_DIR
        if knowledge_source.is_dir():
            for path in sorted(knowledge_source.glob("*.md")):
                shutil.copy2(path, knowledge_destination / path.name)
        prompts_source = self.template_dir / PROMPTS_DIR
        if prompts_source.is_dir():
            shutil.copytree(prompts_source, self.active / PROMPTS_DIR, dirs_exist_ok=True)

    # ------------------------------------------------------------------ 槽位读取
    def _slot_paths(self, directory: Path) -> list[Path]:
        paths = [directory / name for name in self.SLOT_FILES if (directory / name).is_file()]
        knowledge_dir = directory / KNOWLEDGE_DIR
        if knowledge_dir.is_dir():
            paths.extend(sorted(path for path in knowledge_dir.glob("*.md") if path.is_file()))
        prompts_dir = directory / PROMPTS_DIR
        if prompts_dir.is_dir():
            paths.extend(sorted(path for path in prompts_dir.rglob("*.md") if path.is_file()))
        return sorted(paths)

    def _config_hash(self, directory: Path) -> str:
        digest = hashlib.sha256()
        for path in self._slot_paths(directory):
            digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        return digest.hexdigest()

    def _instructions(self, directory: Path | None = None) -> str:
        path = (directory or self.active) / INSTRUCTION_FILE
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _tool_policy(self, directory: Path | None = None) -> dict[str, Any]:
        path = (directory or self.active) / TOOL_POLICY_FILE
        if not path.is_file():
            return {}
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise HarnessHostError(f"{TOOL_POLICY_FILE} is not valid JSON: {error}") from error
        if not isinstance(content, dict):
            raise HarnessHostError(f"{TOOL_POLICY_FILE} must contain a JSON object")
        return content

    def _knowledge_ids(self, directory: Path | None = None) -> list[str]:
        knowledge_dir = (directory or self.active) / KNOWLEDGE_DIR
        if not knowledge_dir.is_dir():
            return []
        return sorted(path.stem for path in knowledge_dir.glob("*.md") if path.is_file())

    # ------------------------------------------------------------------ 契约方法
    def capabilities(self) -> dict[str, Any]:
        return {
            "slots": ["instructions", "knowledge", "tool_policy", "prompts"],
            "actions": sorted(self.policy.allowed_actions),
            "allowed_keys": {action: self.policy.allowed_keys(action) for action in self.policy.allowed_actions},
            "required_knowledge": list(self.policy.required_knowledge),
            "required_sections": list(self.policy.required_sections),
            "max_instruction_chars": self.policy.max_instruction_chars,
            "memory": "none",
            "cache": "none",
            "external_non_rollback_effects": [],
            "task_kinds": {
                "self_check": list(SELF_CHECK_TASKS),
                "sealed_replay": sorted(self.replay_cases),
                "targets": sorted(TARGET_TASKS),
            },
            "layers": {
                LAYER_REPLAY: "密封作业指纹存在且未被改写",
                LAYER_SELF: "槽位契约自检",
                LAYER_TARGET: "可改进目标（基线可失败）",
            },
        }

    def instructions_text(self) -> str:
        """当前激活版本的 instructions 全文（提案器按缺失小节拼接时使用）。"""

        return self._instructions()

    def snapshot(self) -> str:
        snapshot_id = f"S-{uuid.uuid4().hex[:12]}"
        destination = self.snapshots / snapshot_id
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(self.active, destination / "active")
        manifest = {
            "snapshot_id": snapshot_id,
            "created_at": _utc_now(),
            "config_hash": self._config_hash(self.active),
            "knowledge_ids": self._knowledge_ids(),
        }
        (destination / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return snapshot_id

    def stage(self, patch: HarnessPatch) -> str:
        stage_id = f"T-{patch.patch_id}-{uuid.uuid4().hex[:8]}"
        candidate = self.staging / stage_id
        if candidate.exists():
            shutil.rmtree(candidate)
        shutil.copytree(self.active, candidate)
        for operation in patch.operations:
            self._apply_operation(candidate, operation)
        return stage_id

    def activate(self, stage_id: str, fault_point: str | None = None) -> None:
        if fault_point == "write":
            raise HarnessHostError("injected failure before activation write")
        candidate = self.staging / stage_id
        if not candidate.is_dir():
            raise HarnessHostError(f"unknown stage: {stage_id}")
        backup = self.transactions / f"backup-{stage_id}"
        if backup.exists():
            shutil.rmtree(backup)
        self.active.rename(backup)
        if fault_point == "load":
            raise HarnessHostError("injected failure after active slots were moved aside")
        candidate.rename(self.active)
        if fault_point == "register":
            raise HarnessHostError("injected failure before version registration")
        shutil.rmtree(backup)

    def rollback(self, snapshot_id: str) -> None:
        source = self.snapshots / snapshot_id / "active"
        if not source.is_dir():
            raise HarnessHostError(f"unknown snapshot: {snapshot_id}")
        if self.active.exists():
            failed = self.recovery / f"replaced-{uuid.uuid4().hex[:12]}"
            self.active.rename(failed)
        shutil.copytree(source, self.active)
        if not self.healthcheck():
            raise HarnessHostError("restored snapshot failed healthcheck")

    def render(self) -> dict[str, Any]:
        prompts_dir = self.active / PROMPTS_DIR
        prompts = (
            {
                path.relative_to(prompts_dir).as_posix(): _sha256_bytes(path.read_bytes())
                for path in sorted(prompts_dir.rglob("*.md"))
                if path.is_file()
            }
            if prompts_dir.is_dir()
            else {}
        )
        files: dict[str, Any] = {
            INSTRUCTION_FILE: {
                "length": len(self._instructions()),
                "sha256": _sha256_bytes(self._instructions().encode("utf-8")),
            },
            TOOL_POLICY_FILE: self._tool_policy(),
            KNOWLEDGE_DIR: {
                knowledge_id: _sha256_bytes(
                    (self.active / KNOWLEDGE_DIR / f"{knowledge_id}.md").read_bytes()
                )
                for knowledge_id in self._knowledge_ids()
            },
            PROMPTS_DIR: prompts,
        }
        return {"config_hash": self._config_hash(self.active), "slots": files}

    def healthcheck(self) -> bool:
        """结构合法性检查（不含业务契约）。

        ``healthcheck`` 只回答“这套槽位文件是不是可用的状态”，用于回滚后的
        完整性校验；``required_sections``、必需知识文档、``route=verified`` 这类
        业务契约由 ``SELF-*`` 任务判定，二者分开才能允许回滚到缺失业务条目的
        历史版本。
        """

        try:
            if not self._instructions().strip():
                return False
            policy = self._tool_policy()
            if not isinstance(policy.get("validation_required"), bool):
                return False
            knowledge_dir = self.active / KNOWLEDGE_DIR
            for knowledge_id in self._knowledge_ids():
                if not (knowledge_dir / f"{knowledge_id}.md").read_text(encoding="utf-8").strip():
                    return False
            return True
        except (OSError, HarnessHostError):
            return False

    def run_task(self, task_id: str) -> dict[str, Any]:
        if any(task_id.startswith(prefix) for prefix in FORBIDDEN_TASK_PREFIXES):
            raise PermissionError(f"task split is not available to RSI: {task_id}")
        if task_id in SELF_CHECK_TASKS:
            return self._run_self_check(task_id)
        if task_id in TARGET_TASKS:
            return self._run_target(task_id)
        if task_id in self.replay_cases:
            case = dict(self.replay_cases[task_id])
            metrics: dict[str, float] = {}
            for name in ("total_points", "rounds"):
                value = case.get(name)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    metrics[name] = float(value)
            return {
                "task_id": task_id,
                "passed": True,
                "source": "sealed_replay",
                "layer": LAYER_REPLAY,
                "case": case,
                "metrics": metrics,
                "config_hash": self._config_hash(self.active),
            }
        raise KeyError(f"unknown harness task: {task_id}")

    # ------------------------------------------------------------------ 内部实现
    def _run_self_check(self, task_id: str) -> dict[str, Any]:
        if task_id == "SELF-INSTRUCTIONS":
            passed, detail = self._check_instructions()
        elif task_id == "SELF-KNOWLEDGE":
            passed, detail = self._check_knowledge()
        else:
            passed, detail = self._check_tool_policy()
        return {
            "task_id": task_id,
            "passed": passed,
            "detail": detail,
            "label": SELF_CHECK_LABELS[task_id],
            "layer": LAYER_SELF,
            "config_hash": self._config_hash(self.active),
        }

    def _run_target(self, task_id: str) -> dict[str, Any]:
        spec = TARGET_TASKS[task_id]
        knowledge_dir = self.active / KNOWLEDGE_DIR
        path = knowledge_dir / f"{spec['knowledge_id']}.md"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        present = bool(text.strip())
        marker_present = spec["required_marker"] in text
        sizes = [
            item.stat().st_size
            for item in knowledge_dir.glob("*.md")
            if item.is_file()
        ] if knowledge_dir.is_dir() else []
        detail: dict[str, Any] = {
            "knowledge_id": spec["knowledge_id"],
            "present": present,
            "required_marker": spec["required_marker"],
            "marker_present": marker_present,
            "present_ids": self._knowledge_ids(),
            "missing": [] if present else [spec["knowledge_id"]],
        }
        if not present:
            detail["reason"] = "target knowledge document is missing or empty"
        elif not marker_present:
            detail["reason"] = "target knowledge document lacks the required marker"
        return {
            "task_id": task_id,
            "passed": present and marker_present,
            "detail": detail,
            "label": spec["label"],
            "layer": LAYER_TARGET,
            "metrics": {
                "knowledge_docs": float(len(self._knowledge_ids())),
                "knowledge_bytes": float(sum(sizes)),
            },
            "config_hash": self._config_hash(self.active),
        }

    def _check_instructions(self) -> tuple[bool, dict[str, Any]]:
        text = self._instructions()
        missing_sections = [section for section in self.policy.required_sections if section not in text]
        detail = {
            "length": len(text),
            "max_instruction_chars": self.policy.max_instruction_chars,
            "missing_sections": missing_sections,
        }
        if not text.strip():
            detail["reason"] = "instructions slot is empty"
            return False, detail
        if len(text) > self.policy.max_instruction_chars:
            detail["reason"] = "instructions slot exceeds max_instruction_chars"
            return False, detail
        if missing_sections:
            detail["reason"] = "instructions slot is missing required sections"
            return False, detail
        return True, detail

    def _check_knowledge(self) -> tuple[bool, dict[str, Any]]:
        knowledge_dir = self.active / KNOWLEDGE_DIR
        empty: list[str] = []
        missing: list[str] = []
        for knowledge_id in self.policy.required_knowledge:
            path = knowledge_dir / f"{knowledge_id}.md"
            if not path.is_file():
                missing.append(knowledge_id)
            elif not path.read_text(encoding="utf-8").strip():
                empty.append(knowledge_id)
        detail = {
            "required": list(self.policy.required_knowledge),
            "present": self._knowledge_ids(),
            "missing": missing,
            "empty": empty,
        }
        if missing or empty:
            detail["reason"] = "required knowledge documents are missing or empty"
            return False, detail
        return True, detail

    def _check_tool_policy(self) -> tuple[bool, dict[str, Any]]:
        policy = self._tool_policy()
        mismatches: dict[str, Any] = {}
        for key, expected in self.policy.required_tool_config.items():
            if policy.get(key) != expected:
                mismatches[key] = {"expected": expected, "actual": policy.get(key)}
        validation_flag = policy.get("validation_required")
        detail = {
            "policy": policy,
            "required": dict(self.policy.required_tool_config),
            "mismatches": mismatches,
            "validation_required_type": type(validation_flag).__name__,
        }
        if mismatches:
            detail["reason"] = "tool policy does not satisfy required values"
            return False, detail
        if not isinstance(validation_flag, bool):
            detail["reason"] = "validation_required must be a boolean"
            return False, detail
        return True, detail

    def _apply_operation(self, candidate: Path, operation: PatchOperation) -> None:
        if not self.policy.key_allowed(operation.action, operation.key):
            raise HarnessHostError(f"operation is not allowed: {operation.action}/{operation.key}")
        if operation.action == "replace_instruction":
            self._write_instruction(candidate, operation.value)
            return
        if operation.action == "add_or_update_knowledge":
            self._write_knowledge(candidate, operation.key, operation.value)
            return
        if operation.action == "update_tool_config":
            self._write_tool_config(candidate, operation.key, operation.value)
            return
        raise HarnessHostError(f"unsupported harness action: {operation.action}")

    def _write_instruction(self, candidate: Path, value: Any) -> None:
        if not isinstance(value, str) or not value.strip():
            raise HarnessHostError("replace_instruction requires a non-empty string value")
        (candidate / INSTRUCTION_FILE).write_text(value, encoding="utf-8")

    def _write_knowledge(self, candidate: Path, key: str, value: Any) -> None:
        if not KNOWLEDGE_KEY_PATTERN.fullmatch(key):
            raise HarnessHostError(f"knowledge key is not a valid identifier: {key}")
        if not isinstance(value, str) or not value.strip():
            raise HarnessHostError("add_or_update_knowledge requires a non-empty string value")
        knowledge_dir = candidate / KNOWLEDGE_DIR
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        (knowledge_dir / f"{key}.md").write_text(value, encoding="utf-8")

    def _write_tool_config(self, candidate: Path, key: str, value: Any) -> None:
        if key == "validation_required" and not isinstance(value, bool):
            raise HarnessHostError("validation_required must be a boolean value")
        if key == "route" and not isinstance(value, str):
            raise HarnessHostError("route must be a string value")
        path = candidate / TOOL_POLICY_FILE
        current = self._tool_policy(candidate)
        current[key] = value
        path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8")
