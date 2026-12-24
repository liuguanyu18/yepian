"""Deterministic task-replay evaluator."""

from __future__ import annotations

from sciencersi.domain.runs import EvaluationResult, TaskResult
from sciencersi.hosts.base import HostAdapter


class ReplayEvaluator:
    def __init__(self, tasks: list[str], guard_tasks: list[str], version: str = "toy-replay-v1"):
        self.tasks = tuple(tasks)
        self.guard_tasks = tuple(guard_tasks)
        self.version = version

    def evaluate(self, host: HostAdapter) -> EvaluationResult:
        results = []
        for task_id in self.tasks:
            output = host.run_task(task_id)
            results.append(TaskResult(task_id=task_id, passed=bool(output["passed"]), output=output))
        by_id = {result.task_id: result for result in results}
        return EvaluationResult(
            evaluator_version=self.version,
            task_results=tuple(results),
            passed_count=sum(result.passed for result in results),
            guards_passed=all(by_id[task_id].passed for task_id in self.guard_tasks),
            metadata={"config_hash": host.render()["config_hash"]},
        )
