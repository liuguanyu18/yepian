"""阶段2 判定规则测试：M1 动态守卫、M2 基线可判别、M3 判定性质。"""

from __future__ import annotations

import itertools
import unittest

from app.harness.decision import (
    DecisionRules,
    HarnessBaselineNotDiscriminating,
    assert_discriminating,
    decide,
    guard_tasks,
)

from sciencersi.domain.runs import EvaluationResult, TaskResult


def evaluation(passed: dict[str, bool], metrics: dict[str, dict[str, float]] | None = None) -> EvaluationResult:
    metrics = metrics or {}
    results = tuple(
        TaskResult(
            task_id=task_id,
            passed=bool(flag),
            output={"metrics": dict(metrics.get(task_id, {}))},
        )
        for task_id, flag in passed.items()
    )
    return EvaluationResult(
        evaluator_version="test",
        task_results=results,
        passed_count=sum(1 for flag in passed.values() if flag),
        guards_passed=all(passed.values()),
    )


class GuardTighteningTests(unittest.TestCase):
    def test_all_baseline_passing_tasks_become_guards(self) -> None:
        baseline = evaluation({"A": True, "B": True, "C": False})
        self.assertEqual(guard_tasks(baseline, ()), ("A", "B"))
        self.assertEqual(guard_tasks(baseline, ("C",)), ("A", "B", "C"))

    def test_declared_guard_missing_from_candidate_counts_as_failed(self) -> None:
        baseline = evaluation({"A": True, "B": False})
        candidate = evaluation({"A": True})
        verdict = decide(baseline, candidate, DecisionRules(declared_guards=("B",)))
        self.assertFalse(verdict.accepted)
        self.assertIn("B", verdict.guards_failed)


class BaselineDiscriminationTests(unittest.TestCase):
    def test_all_green_is_refused(self) -> None:
        with self.assertRaises(HarnessBaselineNotDiscriminating):
            assert_discriminating(evaluation({"A": True, "B": True}))

    def test_all_red_is_refused(self) -> None:
        with self.assertRaises(HarnessBaselineNotDiscriminating):
            assert_discriminating(evaluation({"A": False, "B": False}))

    def test_single_task_is_refused(self) -> None:
        with self.assertRaises(HarnessBaselineNotDiscriminating):
            assert_discriminating(evaluation({"A": True}))

    def test_mixed_baseline_is_accepted_as_discriminating(self) -> None:
        assert_discriminating(evaluation({"A": True, "B": False}))


class VerdictPropertyTests(unittest.TestCase):
    """穷举 3 任务的所有组合，验证判定性质。"""

    def test_guard_regression_is_never_accepted(self) -> None:
        baseline = evaluation({"A": True, "B": True, "C": False})
        for flags in itertools.product([False, True], repeat=3):
            candidate = evaluation(dict(zip(("A", "B", "C"), flags)))
            verdict = decide(baseline, candidate, DecisionRules())
            if not all(flags[:2]):
                with self.subTest(flags=flags):
                    self.assertFalse(verdict.accepted)
                    self.assertTrue(verdict.guards_failed or verdict.regressions)

    def test_acceptance_requires_an_improvement(self) -> None:
        baseline = evaluation({"A": True, "B": True, "C": False})
        same = decide(baseline, evaluation({"A": True, "B": True, "C": False}), DecisionRules())
        self.assertFalse(same.accepted)
        self.assertIn("没有严格改进", same.reason)
        improved = decide(baseline, evaluation({"A": True, "B": True, "C": True}), DecisionRules())
        self.assertTrue(improved.accepted)
        self.assertEqual(improved.improvements, ("C",))

    def test_unexpected_task_is_rejected(self) -> None:
        baseline = evaluation({"A": True, "B": False})
        candidate = evaluation({"A": True, "B": True, "Z": True})
        verdict = decide(baseline, candidate, DecisionRules())
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.unexpected_tasks, ("Z",))


class MetricToleranceTests(unittest.TestCase):
    def test_min_direction_regression_is_rejected(self) -> None:
        baseline = evaluation({"A": True, "B": False}, {"A": {"rounds": 5.0}})
        candidate = evaluation({"A": True, "B": True}, {"A": {"rounds": 6.0}})
        verdict = decide(
            baseline, candidate, DecisionRules(metric_directions={"rounds": "min"})
        )
        self.assertFalse(verdict.accepted)
        self.assertEqual(len(verdict.metric_regressions), 1)

    def test_tolerance_absorbs_small_regression(self) -> None:
        baseline = evaluation({"A": True, "B": False}, {"A": {"rounds": 5.0}})
        candidate = evaluation({"A": True, "B": True}, {"A": {"rounds": 5.5}})
        verdict = decide(
            baseline,
            candidate,
            DecisionRules(metric_directions={"rounds": "min"}, metric_tolerance=1.0),
        )
        self.assertTrue(verdict.accepted)
        self.assertEqual(verdict.metric_regressions, ())

    def test_max_direction_improvement_is_recorded(self) -> None:
        baseline = evaluation({"A": True, "B": False}, {"A": {"total_points": 6.0}})
        candidate = evaluation({"A": True, "B": True}, {"A": {"total_points": 8.0}})
        verdict = decide(baseline, candidate, DecisionRules())
        self.assertTrue(verdict.accepted)
        self.assertEqual(len(verdict.metric_improvements), 1)
        self.assertIn("A.total_points", verdict.metric_improvements[0])


if __name__ == "__main__":
    unittest.main()
