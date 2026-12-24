from __future__ import annotations

import csv
import asyncio
import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.evaluation_service import EvaluationService
from app.exe_runner import ExeRunResult


class EvaluationServiceTest(unittest.IsolatedAsyncioTestCase):
    """使用假 EXE 覆盖批量编排、CSV 聚合和中间文件策略。"""

    async def asyncSetUp(self) -> None:
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.work_root = self.temp_dir / "jobs"
        self.default_input_path = self.temp_dir / "default_input.json"
        self.default_input_path.write_text(
            json.dumps(
                {
                    "meta": {"format": "test", "version": 1},
                    "x1": 10,
                    "x2": 2,
                    "_test_mode": "success",
                    "stage_count": 2,
                    "stages": [
                        {"index": 1, "name": "Stage_01", "design": {"speed": 100}},
                        {"index": 2, "name": "Stage_02", "design": {"speed": 200}},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.fake_evaluator = Path(__file__).with_name("fake_evaluator.py")
        self.service = self.make_service(keep_failed=True)

    async def asyncTearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def make_service(
        self,
        *,
        keep_failed: bool,
        max_concurrent: int = 8,
    ) -> EvaluationService:
        return EvaluationService(
            exe_path=Path(sys.executable),
            fixed_arguments=[str(self.fake_evaluator)],
            work_root=self.work_root,
            input_argument="--input",
            output_argument="--output",
            default_input_path=self.default_input_path,
            default_timeout_seconds=5,
            max_grid_points=1500,
            max_concurrent_executions=max_concurrent,
            launch_via_cmd=False,
            keep_failed_point_artifacts=keep_failed,
        )

    def read_rows(self, job_id: str) -> list[dict[str, str]]:
        with self.service.get_result_path(job_id).open(
            "r",
            encoding="utf-8",
            newline="",
        ) as file:
            return list(csv.DictReader(file))

    async def test_success_returns_batch_metadata_csv_and_deletes_point_files(self) -> None:
        response = await self.service.evaluate(
            parameters={"x2": 2.5, "stages": [{"index": 2, "design": {"speed": 250}}]}
        )

        self.assertTrue(response["success"])
        self.assertEqual(
            set(response),
            {
                "success",
                "job_id",
                "duration_ms",
                "total_points",
                "succeeded_points",
                "failed_points",
            },
        )
        self.assertEqual(response["total_points"], 1)
        self.assertEqual(response["succeeded_points"], 1)
        self.assertNotIn("exit_code", response)

        rows = self.read_rows(response["job_id"])
        self.assertEqual(rows[0]["input.x1"], "10")
        self.assertEqual(rows[0]["input.x2"], "2.5")
        self.assertEqual(rows[0]["input.stages[1].design.speed"], "100")
        self.assertEqual(rows[0]["input.stages[2].design.speed"], "250")
        self.assertNotIn("output.说明", rows[0])
        self.assertEqual(rows[0]["output.stages[1].Ma1"], "2.5")
        self.assertEqual(rows[0]["message"], "calculated")
        self.assertFalse(
            (self.work_root / response["job_id"] / "points").exists()
        )

    async def test_partial_failure_continues_and_retains_only_failed_point(self) -> None:
        response = await self.service.evaluate(parameters={"x2": [2, -999, 3]})

        self.assertTrue(response["success"])
        self.assertEqual(response["total_points"], 3)
        self.assertEqual(response["succeeded_points"], 2)
        self.assertEqual(response["failed_points"], 1)

        rows = self.read_rows(response["job_id"])
        self.assertEqual(rows[0]["message"], "calculated")
        self.assertTrue(rows[1]["message"].startswith("PROCESS_EXIT_NONZERO"))
        self.assertIn("fake evaluator stdout diagnostic for x2=-999", rows[1]["message"])
        self.assertEqual(rows[2]["message"], "calculated")
        points_root = self.work_root / response["job_id"] / "points"
        self.assertFalse((points_root / "000001").exists())
        self.assertTrue((points_root / "000002" / "input.json").is_file())
        self.assertTrue((points_root / "000002" / "stderr.log").is_file())
        self.assertFalse((points_root / "000003").exists())

    async def test_all_failed_returns_error_but_still_produces_csv(self) -> None:
        response = await self.service.evaluate(
            parameters={"_test_mode": "nonzero", "x2": [1, 2]}
        )

        self.assertFalse(response["success"])
        self.assertEqual(response["error_code"], "ALL_POINTS_FAILED")
        self.assertEqual(response["failed_points"], 2)
        rows = self.read_rows(response["job_id"])
        self.assertTrue(all(row["message"] != "calculated" for row in rows))

    async def test_disabled_artifact_switch_deletes_failed_point_files(self) -> None:
        service = self.make_service(keep_failed=False)
        response = await service.evaluate(parameters={"_test_mode": "no_output"})

        self.assertFalse(response["success"])
        self.assertTrue(service.get_result_path(response["job_id"]).is_file())
        self.assertFalse(
            (self.work_root / response["job_id"] / "points").exists()
        )

    async def test_task_validation_error_does_not_create_csv(self) -> None:
        response = await self.service.evaluate(parameters={"misspelled": 1})

        self.assertFalse(response["success"])
        self.assertEqual(response["error_code"], "INPUT_VALIDATION_ERROR")
        self.assertEqual(response["total_points"], 0)
        with self.assertRaises(Exception):
            self.service.get_result_path(response["job_id"])

    async def test_invalid_output_and_timeout_become_failed_rows(self) -> None:
        invalid = await self.service.evaluate(parameters={"_test_mode": "invalid_json"})
        self.assertEqual(invalid["error_code"], "ALL_POINTS_FAILED")
        self.assertIn("OUTPUT_INVALID", self.read_rows(invalid["job_id"])[0]["message"])

        timeout = await self.service.evaluate(
            parameters={"_test_mode": "timeout"},
            timeout_seconds=0.2,
        )
        self.assertEqual(timeout["error_code"], "ALL_POINTS_FAILED")
        self.assertEqual(self.read_rows(timeout["job_id"])[0]["message"], "time out")

    async def test_invalid_job_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.service.get_result_path("../result")

    async def test_one_job_runs_at_most_eight_points_and_preserves_csv_order(self) -> None:
        active = 0
        maximum_active = 0

        async def fake_run_exe(**kwargs) -> ExeRunResult:
            nonlocal active, maximum_active
            input_data = json.loads(kwargs["input_path"].read_text(encoding="utf-8"))
            active += 1
            maximum_active = max(maximum_active, active)
            try:
                # 编号越小等待越久，刻意让完成顺序与 point_index 不同。
                await asyncio.sleep((17 - input_data["x2"]) * 0.001)
                kwargs["output_path"].write_text(
                    json.dumps({"各级结果": [{"级号": 1}]}),
                    encoding="utf-8",
                )
                return ExeRunResult(0, 1, False, 1234, ["fake"])
            finally:
                active -= 1

        with patch("app.evaluation_service.run_exe", new=fake_run_exe):
            response = await self.service.evaluate(parameters={"x2": list(range(1, 17))})

        self.assertTrue(response["success"])
        self.assertEqual(maximum_active, 8)
        rows = self.read_rows(response["job_id"])
        self.assertEqual([int(row["point_index"]) for row in rows], list(range(1, 17)))
        self.assertEqual([int(row["input.x2"]) for row in rows], list(range(1, 17)))

    async def test_two_jobs_share_the_same_global_eight_execution_slots(self) -> None:
        active = 0
        maximum_active = 0

        async def fake_run_exe(**kwargs) -> ExeRunResult:
            nonlocal active, maximum_active
            active += 1
            maximum_active = max(maximum_active, active)
            try:
                await asyncio.sleep(0.01)
                kwargs["output_path"].write_text(
                    '{"各级结果": [{"级号": 1}]}', encoding="utf-8"
                )
                return ExeRunResult(0, 1, False, 1234, ["fake"])
            finally:
                active -= 1

        with patch("app.evaluation_service.run_exe", new=fake_run_exe):
            first, second = await asyncio.gather(
                self.service.evaluate(parameters={"x2": list(range(1, 13))}),
                self.service.evaluate(parameters={"x2": list(range(21, 33))}),
            )

        self.assertTrue(first["success"])
        self.assertTrue(second["success"])
        self.assertEqual(maximum_active, 8)

    async def test_invalid_concurrency_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "greater than 0"):
            self.make_service(keep_failed=True, max_concurrent=0)


if __name__ == "__main__":
    unittest.main()
