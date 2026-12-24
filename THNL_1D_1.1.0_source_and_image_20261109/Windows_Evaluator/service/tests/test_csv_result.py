from __future__ import annotations

import csv
import shutil
import sys
import unittest
import uuid
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.csv_result import PointRecord, write_result_csv


class CsvResultTest(unittest.TestCase):
    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        self.temp_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_writes_one_row_per_point_and_blanks_failed_output(self) -> None:
        input_data = {
            "stages": [
                {"index": 1, "design": {"speed": 10000}},
                {"index": 2, "design": {"speed": 11000}},
            ]
        }
        records = [
            PointRecord(
                point_index=1,
                input_data=input_data,
                output_data={
                    "meta": {"format": "must_be_removed"},
                    "各级结果": [
                        {
                            "压比": 1.8,
                            "AN2(X1e6)": 44.2387,
                            "Alf1(轴向°)": -68,
                            "Cp_2": 1360.2,
                            "转速(r/min)": 10500,
                        },
                        {"Ma1": 1.2},
                    ],
                    "字段来源": {"压比": "计算"},
                    "总览": {"总功率(kW)": 58026.3},
                },
                status="succeeded",
                message="pass",
            ),
            PointRecord(
                point_index=2,
                input_data=input_data,
                output_data=None,
                status="failed",
                message="stdout diagnostic, with comma",
            ),
        ]
        csv_path = self.temp_dir / "result.csv"
        write_result_csv(csv_path, records)

        with csv_path.open("r", encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["input.stages[1].design.speed"], "10000")
        self.assertEqual(rows[0]["output.stages[1].Pi_Stage"], "1.8")
        self.assertEqual(rows[0]["output.stages[1].AN2"], "44.2387")
        self.assertEqual(rows[0]["output.stages[1].Alf1_deg"], "-68")
        self.assertEqual(rows[0]["output.stages[1].Cp_2"], "1360.2")
        self.assertEqual(rows[0]["output.stages[1].N_Rotating"], "10500")
        self.assertEqual(rows[0]["output.stages[2].Ma1"], "1.2")
        self.assertEqual(rows[0]["message"], "pass")
        self.assertEqual(rows[1]["output.stages[1].Pi_Stage"], "")
        self.assertEqual(rows[1]["message"], "stdout diagnostic, with comma")
        output_headers = [name for name in rows[0] if name.startswith("output.")]
        self.assertTrue(all(name.isascii() for name in output_headers))
        self.assertFalse(any("(" in name or ")" in name for name in output_headers))
        self.assertFalse(any("meta" in name for name in output_headers))
        self.assertFalse(any("总览" in name or "字段来源" in name for name in output_headers))
        self.assertNotIn("status", rows[1])
        self.assertNotIn("exit_code", rows[1])
        self.assertNotIn("duration_ms", rows[1])
        self.assertNotIn("error", rows[1])


if __name__ == "__main__":
    unittest.main()
