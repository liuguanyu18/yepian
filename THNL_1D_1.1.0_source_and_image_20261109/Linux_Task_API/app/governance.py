"""P0 治理控制面：只读边界、版本指纹、版本账本与候选事务。

本模块只依赖标准库，便于在不启动服务的条件下做单元测试。
它解决四个工程问题：

1. 评估器、输入契约、封闭测试集、发布规则和资源账本不允许被改进流程改写；
2. 每次任务与经验记录必须绑定可复现的版本指纹；
3. 候选版本只有在守卫全部通过、没有指标回退且至少一项严格改进时才可接受；
4. 任何文件级变更都必须先快照，失败可回滚。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any, Iterable, Mapping


GOVERNANCE_SCHEMA = "thnl.governance.v1"
_LEDGER_SCHEMA = "thnl.version-ledger.v1"


class ReadOnlyViolation(PermissionError):
    """尝试写入受保护对象。"""


class GovernanceError(ValueError):
    """治理配置或候选判定不满足约束。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class ReadOnlyTarget:
    target_id: str
    description: str
    path: Path

    def resolved(self) -> Path:
        return Path(self.path).expanduser().resolve()

    def contains(self, candidate: Path) -> bool:
        resolved_candidate = Path(candidate).expanduser().resolve()
        target = self.resolved()
        if resolved_candidate == target:
            return True
        try:
            resolved_candidate.relative_to(target)
            return True
        except ValueError:
            return False


def default_read_only_targets(
    *,
    evaluator_root: Path | None = None,
    input_contract_path: Path | None = None,
    sealed_test_set: Path | None = None,
    release_rules: Path | None = None,
    resource_ledger: Path | None = None,
) -> tuple[ReadOnlyTarget, ...]:
    """声明不可被模型或改进算子写入的对象。

    路径可以不存在；治理检查按解析后的路径做包含判断，因此后续创建同名
    文件同样会被拒绝。未配置的对象不会出现在清单里，避免把“未知”当成
    “已保护”。
    """

    declared = (
        (
            "evaluator",
            "Windows Evaluator 与闭源 1D_Design.exe，只能替换整个发布版本",
            evaluator_root,
        ),
        (
            "input_contract",
            "Evaluator 输入契约模板，任务运行期不可改写",
            input_contract_path,
        ),
        (
            "sealed_test_set",
            "封闭验证/测试集，不得被候选版本读取后反向优化",
            sealed_test_set,
        ),
        (
            "release_rules",
            "验收与发布规则，候选版本不得修改",
            release_rules,
        ),
        (
            "resource_ledger",
            "资源账本与版本账本，只允许追加",
            resource_ledger,
        ),
    )
    return tuple(
        ReadOnlyTarget(target_id, description, Path(path))
        for target_id, description, path in declared
        if path is not None
    )


class GovernancePolicy:
    def __init__(self, targets: Iterable[ReadOnlyTarget]):
        self.targets = tuple(targets)

    def find(self, path: Path) -> ReadOnlyTarget | None:
        for target in self.targets:
            if target.contains(path):
                return target
        return None

    def assert_writable(self, path: Path) -> None:
        target = self.find(path)
        if target is not None:
            raise ReadOnlyViolation(
                f"{path} is read-only ({target.target_id}): {target.description}"
            )

    def describe(self) -> list[dict[str, str]]:
        return [
            {
                "id": target.target_id,
                "description": target.description,
                "path": str(target.resolved()),
            }
            for target in self.targets
        ]


def build_release_fingerprint(
    *,
    image: str,
    input_contract: Mapping[str, Any],
    model_config_sha256: str = "",
    evaluator_binary_sha256: str = "",
    runtime_policy: Mapping[str, Any] | None = None,
    harness: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造任务的完整版本指纹。

    契约三元组（format/version/sha256）是硬性要求；其余可选项在缺失时记为
    ``null``，避免把“未知”伪装成“一致”。``harness`` 只在治理开关开启时传入，
    关闭时不出现该 facet，指纹与接入前逐字节一致。
    """

    contract_format = str(input_contract.get("format") or "").strip()
    contract_version = input_contract.get("version")
    contract_sha256 = str(input_contract.get("sha256") or "").strip().lower()
    if not contract_format or contract_version is None or not contract_sha256:
        raise GovernanceError(
            "input_contract requires format, version and sha256 to build a release fingerprint."
        )
    if not str(image or "").strip():
        raise GovernanceError("image is required to build a release fingerprint.")

    facets: dict[str, Any] = {
        "image": str(image),
        "input_contract": {
            "format": contract_format,
            "version": contract_version,
            "sha256": contract_sha256,
        },
        "model_config_sha256": model_config_sha256 or None,
        "evaluator_binary_sha256": evaluator_binary_sha256 or None,
        "runtime_policy": dict(runtime_policy or {}),
    }
    if harness is not None:
        facets["harness"] = dict(harness)
    return {
        "schema": GOVERNANCE_SCHEMA,
        "fingerprint": sha256_text(canonical_json(facets)),
        "facets": facets,
    }


def decide_candidate(
    baseline: Mapping[str, float],
    candidate: Mapping[str, float],
    *,
    guards: Mapping[str, bool],
    maximize: Iterable[str],
    tolerance: float = 0.0,
) -> dict[str, Any]:
    """按“守卫全过 + 无回退 + 至少一项严格改进”判定候选是否被接受。"""

    maximize_set = set(maximize)
    failed_guards = sorted(name for name, passed in guards.items() if not passed)
    missing = sorted(set(baseline) - set(candidate))
    regressions: list[str] = []
    improvements: list[str] = []

    for name, base_value in baseline.items():
        if name not in candidate:
            continue
        delta = float(candidate[name]) - float(base_value)
        if name in maximize_set:
            if delta < -abs(tolerance):
                regressions.append(name)
            elif delta > abs(tolerance):
                improvements.append(name)
        else:
            if delta > abs(tolerance):
                regressions.append(name)
            elif delta < -abs(tolerance):
                improvements.append(name)

    accepted = not failed_guards and not missing and not regressions and bool(improvements)
    return {
        "accepted": accepted,
        "failed_guards": failed_guards,
        "missing_metrics": missing,
        "regressions": regressions,
        "improvements": improvements,
        "baseline": dict(baseline),
        "candidate": dict(candidate),
    }


class VersionLedger:
    """只追加、可校验的版本账本。

    每条记录携带 ``previous_hash`` 与 ``entry_hash``，篡改任意一行都会在
    ``verify()`` 中暴露。
    """

    def __init__(self, path: Path):
        self.path = Path(path)

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        records: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
        return records

    def append(self, kind: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        records = self.entries()
        record: dict[str, Any] = {
            "schema": _LEDGER_SCHEMA,
            "sequence": len(records) + 1,
            "kind": str(kind),
            "recorded_at": _now(),
            "previous_hash": records[-1]["entry_hash"] if records else "",
            "payload": dict(payload),
        }
        record["entry_hash"] = sha256_text(canonical_json(record))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical_json(record) + "\n")
        return record

    def verify(self) -> dict[str, Any]:
        records = self.entries()
        previous = ""
        problems: list[dict[str, Any]] = []
        for position, record in enumerate(records, start=1):
            body = {key: value for key, value in record.items() if key != "entry_hash"}
            expected_hash = sha256_text(canonical_json(body))
            if record.get("entry_hash") != expected_hash:
                problems.append({"sequence": record.get("sequence"), "reason": "hash_mismatch"})
            if record.get("previous_hash") != previous:
                problems.append({"sequence": record.get("sequence"), "reason": "broken_chain"})
            previous = str(record.get("entry_hash") or "")
        return {
            "valid": not problems,
            "entry_count": len(records),
            "last_hash": previous,
            "problems": problems,
        }


class FileTransaction:
    """治理清单内的文件变更事务：快照 → 原子写入 → 接受或回滚。"""

    def __init__(self, root: Path, policy: GovernancePolicy | None = None):
        self.root = Path(root).resolve()
        self.policy = policy
        self._backups: dict[Path, bytes | None] = {}
        self._applied = False

    def _target(self, name: str) -> Path:
        path = (self.root / name).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise GovernanceError(f"Transaction path escapes root: {name}") from exc
        if self.policy is not None:
            self.policy.assert_writable(path)
        return path

    def apply(self, changes: Mapping[str, str]) -> None:
        if self._applied:
            raise GovernanceError("Transaction already applied; create a new transaction.")
        for name, content in changes.items():
            path = self._target(name)
            self._backups[path] = path.read_bytes() if path.is_file() else None
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f".{path.name}.staged-{os.getpid()}")
            temporary.write_text(str(content), encoding="utf-8")
            os.replace(temporary, path)
        self._applied = True

    def accept(self) -> None:
        self._backups.clear()
        self._applied = False

    def rollback(self) -> None:
        for path, original in self._backups.items():
            if original is None:
                path.unlink(missing_ok=True)
            else:
                temporary = path.with_name(f".{path.name}.rollback-{os.getpid()}")
                temporary.write_bytes(original)
                os.replace(temporary, path)
        self._backups.clear()
        self._applied = False


def record_task_release(
    workspace: Path,
    fingerprint: Mapping[str, Any],
    ledger: VersionLedger,
) -> dict[str, Any]:
    """把版本指纹写入任务工作区，并追加到版本账本。"""

    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": GOVERNANCE_SCHEMA,
        "recorded_at": _now(),
        **dict(fingerprint),
    }
    target = workspace / "release.json"
    temporary = target.with_name(f".{target.name}.staged-{os.getpid()}")
    temporary.write_text(canonical_json(payload), encoding="utf-8")
    os.replace(temporary, target)
    ledger.append(
        "task_release",
        {
            "workspace": str(workspace),
            "fingerprint": payload["fingerprint"],
            "facets": payload.get("facets"),
        },
    )
    return payload
