"""密封重放集加载与评估器装配。

阶段1 的评估器不跑 Docker、不跑 Evaluator，只做两件确定性的事：

1. ``FrozenEvaluator`` 绑定 ``evaluator.json``，文件一旦被改写立即报错；
2. ``SealedReplay`` 校验 ``manifest.json`` 中登记的文件哈希，任何文件被
   增删改都会在加载期失败。

评估重复 k=3 次并要求结果完全一致（M5 判据），不一致即视为重放不稳定，
候选补丁会被回滚。
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from . import ensure_vendor_path

ensure_vendor_path()

from sciencersi.domain.runs import EvaluationResult  # noqa: E402
from sciencersi.evaluation.frozen import FrozenEvaluator  # noqa: E402
from sciencersi.hosts.base import HostAdapter  # noqa: E402


MANIFEST_FILE = "manifest.json"
EVALUATOR_FILE = "evaluator.json"
CASES_FILE = "cases.jsonl"
EXCLUSIONS_FILE = "exclusions.jsonl"


class SealedReplayError(RuntimeError):
    """密封重放集缺失、被改写或格式不合法。"""


class ReplayInstability(RuntimeError):
    """同一版本重复重放得到不同结果。"""


@dataclass(frozen=True)
class SealedReplay:
    version: str
    cases: dict[str, dict[str, Any]]
    exclusions: tuple[dict[str, Any], ...]
    digest: str
    files: tuple[str, ...]

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.cases))

    def describe(self) -> dict[str, Any]:
        status_counts: dict[str, int] = {}
        for case in self.cases.values():
            status = str(case.get("status") or "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
        return {
            "version": self.version,
            "digest": self.digest,
            "case_count": len(self.cases),
            "excluded_count": len(self.exclusions),
            "recorded_status": status_counts,
            "files": list(self.files),
        }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_sealed_replay(root: Path) -> SealedReplay:
    root = Path(root)
    manifest_path = root / MANIFEST_FILE
    if not manifest_path.is_file():
        raise SealedReplayError(f"sealed replay manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SealedReplayError(f"sealed replay manifest is not valid JSON: {error}") from error

    declared = manifest.get("files")
    if not isinstance(declared, dict) or not declared:
        raise SealedReplayError("sealed replay manifest must declare file hashes")

    digest_entries: list[str] = []
    for name, expected in sorted(declared.items()):
        path = root / name
        if not path.is_file():
            raise SealedReplayError(f"sealed replay file is missing: {name}")
        actual = _sha256(path)
        if str(expected).lower() != actual:
            raise SealedReplayError(f"sealed replay file has been modified: {name}")
        digest_entries.append(f"{name}:{actual}")

    version = str(manifest.get("evaluator_version") or "").strip()
    if not version:
        raise SealedReplayError("sealed replay manifest must declare evaluator_version")

    cases: dict[str, dict[str, Any]] = {}
    cases_path = root / CASES_FILE
    if not cases_path.is_file():
        raise SealedReplayError(f"sealed replay cases not found: {cases_path}")
    for line_number, line in enumerate(cases_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as error:
            raise SealedReplayError(f"{CASES_FILE}:{line_number} is not valid JSON: {error}") from error
        case_id = str(case.get("case_id") or "").strip()
        if not case_id:
            raise SealedReplayError(f"{CASES_FILE}:{line_number} has no case_id")
        if case_id in cases:
            raise SealedReplayError(f"duplicate sealed replay case: {case_id}")
        cases[case_id] = case

    exclusions: list[dict[str, Any]] = []
    exclusions_path = root / EXCLUSIONS_FILE
    if exclusions_path.is_file():
        for line_number, line in enumerate(
            exclusions_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = line.strip()
            if not line:
                continue
            try:
                exclusions.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise SealedReplayError(
                    f"{EXCLUSIONS_FILE}:{line_number} is not valid JSON: {error}"
                ) from error

    if not cases:
        raise SealedReplayError("sealed replay set contains no cases")

    return SealedReplay(
        version=version,
        cases=cases,
        exclusions=tuple(exclusions),
        digest=hashlib.sha256("\n".join(digest_entries).encode("utf-8")).hexdigest(),
        files=tuple(sorted(declared)),
    )


def load_evaluator_config(root: Path) -> dict[str, Any]:
    """读取密封评估器配置（任务清单、声明守卫、指标方向、重复次数）。"""

    path = Path(root) / EVALUATOR_FILE
    if not path.is_file():
        raise SealedReplayError(f"sealed evaluator config not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SealedReplayError(f"sealed evaluator config is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise SealedReplayError("sealed evaluator config must contain a JSON object")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise SealedReplayError("sealed evaluator config must declare a non-empty tasks list")
    return data


class StableEvaluator:
    """重复 k 次重放并要求结果一致。"""

    def __init__(self, inner: FrozenEvaluator, repeats: int = 3):
        if repeats < 1:
            raise ValueError("repeats must be >= 1")
        self.inner = inner
        self.repeats = repeats

    def evaluate(self, host: HostAdapter) -> EvaluationResult:
        results = [self.inner.evaluate(host) for _ in range(self.repeats)]
        reference = _signature(results[0])
        for attempt in results[1:]:
            if _signature(attempt) != reference:
                raise ReplayInstability("sealed replay is not deterministic across repeats")
        return results[0]


def _signature(result: EvaluationResult) -> tuple[Any, ...]:
    return (
        result.passed_count,
        result.guards_passed,
        tuple((item.task_id, item.passed) for item in result.task_results),
    )


def build_evaluator(replay_root: Path) -> StableEvaluator:
    evaluator_path = Path(replay_root) / EVALUATOR_FILE
    if not evaluator_path.is_file():
        raise SealedReplayError(f"sealed evaluator config not found: {evaluator_path}")
    return StableEvaluator(FrozenEvaluator(evaluator_path))
