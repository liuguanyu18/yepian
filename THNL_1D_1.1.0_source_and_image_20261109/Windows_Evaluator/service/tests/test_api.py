from __future__ import annotations

import importlib.util
import shutil
import sys
import unittest
import uuid
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))


@unittest.skipUnless(
    importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
    "FastAPI/httpx are not installed in the current Python environment.",
)
class ApiTest(unittest.TestCase):
    def test_health_endpoint_reports_batch_configuration(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app, config

        response = TestClient(app).get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(
            response.json()["max_grid_points"],
            config.max_grid_points,
        )
        self.assertEqual(
            response.json()["max_concurrent_executions"],
            config.max_concurrent_executions,
        )

    def test_get_result_downloads_csv(self) -> None:
        from fastapi.testclient import TestClient

        from app import main as main_module

        job_id = "2db9a7c3b6c84f9691c8c81c74a3f51a"
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            csv_path = temp_dir / "result.csv"
            csv_path.write_text("point_index,message\n1,pass\n", encoding="utf-8")

            class FakeService:
                def get_result_path(self, requested_job_id: str) -> Path:
                    self.requested_job_id = requested_job_id
                    return csv_path

            original_service = main_module.service
            try:
                main_module.service = FakeService()
                response = TestClient(main_module.app).get(f"/results/{job_id}")
            finally:
                main_module.service = original_service
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/csv"))
        self.assertIn(f"result_{job_id}.csv", response.headers["content-disposition"])
        self.assertEqual(
            response.text.splitlines(),
            ["point_index,message", "1,pass"],
        )

    def test_get_result_can_select_columns_in_requested_order(self) -> None:
        from fastapi.testclient import TestClient

        from app import main as main_module

        job_id = "2db9a7c3b6c84f9691c8c81c74a3f51a"
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            csv_path = temp_dir / "result.csv"
            csv_path.write_text(
                "point_index,output.stages[1].Power,message\n"
                "1,31026.3,calculated\n"
                "2,,failure detail\n",
                encoding="utf-8",
            )

            class FakeService:
                def get_result_path(self, requested_job_id: str) -> Path:
                    return csv_path

            original_service = main_module.service
            try:
                main_module.service = FakeService()
                client = TestClient(main_module.app)
                response = client.get(
                    f"/results/{job_id}",
                    params=[
                        ("columns", "message"),
                        ("columns", "point_index"),
                    ],
                )
                unknown = client.get(
                    f"/results/{job_id}",
                    params={"columns": "not.a.column"},
                )
                duplicate = client.get(
                    f"/results/{job_id}",
                    params=[
                        ("columns", "message"),
                        ("columns", "message"),
                    ],
                )
            finally:
                main_module.service = original_service
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            f"result_{job_id}_selected.csv",
            response.headers["content-disposition"],
        )
        self.assertEqual(
            response.text.splitlines(),
            ["message,point_index", "calculated,1", "failure detail,2"],
        )
        self.assertEqual(unknown.status_code, 400)
        self.assertIn("Unknown CSV columns", unknown.json()["detail"])
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("Duplicate CSV columns", duplicate.json()["detail"])

    def test_get_result_rejects_invalid_job_id_and_reports_missing_csv(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        client = TestClient(app)
        invalid = client.get("/results/not-a-job-id")
        missing = client.get(
            "/results/ffffffffffffffffffffffffffffffff"
        )

        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(missing.status_code, 404)


if __name__ == "__main__":
    unittest.main()
