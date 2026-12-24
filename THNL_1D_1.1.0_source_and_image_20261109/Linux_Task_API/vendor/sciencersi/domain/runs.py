"""Run result and scientific evidence-level models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EvidenceLevel(StrEnum):
    PREDICTED = "PREDICTED"
    SELF_CONSISTENCY = "SELF_CONSISTENCY"
    SIMULATED = "SIMULATED"
    DATABASE_SUPPORTED = "DATABASE_SUPPORTED"
    EXPERT_REVIEWED = "EXPERT_REVIEWED"
    WET_LAB_MEASURED = "WET_LAB_MEASURED"


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    passed: bool
    output: dict[str, Any]


@dataclass(frozen=True)
class EvaluationResult:
    evaluator_version: str
    task_results: tuple[TaskResult, ...]
    passed_count: int
    guards_passed: bool
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluator_version": self.evaluator_version,
            "task_results": [
                {"task_id": item.task_id, "passed": item.passed, "output": item.output}
                for item in self.task_results
            ],
            "passed_count": self.passed_count,
            "guards_passed": self.guards_passed,
            "metadata": self.metadata,
        }
