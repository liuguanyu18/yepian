from __future__ import annotations

import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.errors import GridSizeExceededError, InputValidationError
from app.input_builder import build_input_grid, merge_with_defaults


def default_input() -> dict:
    return {
        "meta": {"format": "1d_design_input", "version": 1},
        "total_parameters": {"p4_kpa": 1080, "ratio": 0.8},
        "stage_count": 2,
        "stages": [
            {
                "index": 1,
                "name": "Stage_01",
                "design": {"n_rotating_rpm": 10500, "miu_stage": 0.8},
            },
            {
                "index": 2,
                "name": "Stage_02",
                "design": {"n_rotating_rpm": 10500, "miu_stage": 0.7},
            },
        ],
    }


class InputBuilderTest(unittest.TestCase):
    """验证白名单校验、默认值补全和参数网格展开。"""

    def setUp(self) -> None:
        TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
        self.temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.default_path = self.temp_dir / "default_input.json"
        self.default_path.write_text(
            json.dumps(default_input(), ensure_ascii=False),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def build(self, overrides: dict, maximum: int = 1500) -> list[dict]:
        return build_input_grid(
            default_input_path=self.default_path,
            overrides=overrides,
            max_grid_points=maximum,
        )

    def test_partial_stage_is_merged_by_index(self) -> None:
        result = merge_with_defaults(
            default_input=default_input(),
            overrides={
                "stages": [
                    {"index": 2, "design": {"miu_stage": 0.95}},
                ]
            },
        )

        self.assertEqual(result["stages"][0]["design"]["miu_stage"], 0.8)
        self.assertEqual(result["stages"][1]["design"]["miu_stage"], 0.95)
        self.assertEqual(result["stages"][1]["design"]["n_rotating_rpm"], 10500)

    def test_request_stage_count_is_ignored_and_default_value_is_preserved(self) -> None:
        for supplied_value in (1, 2, 99, "wrong", [1, 2], None):
            with self.subTest(supplied_value=supplied_value):
                points = self.build({"stage_count": supplied_value})
                self.assertEqual(len(points), 1)
                self.assertEqual(points[0]["stage_count"], 2)
                self.assertEqual(len(points[0]["stages"]), 2)

    def test_unknown_nested_field_reports_full_path(self) -> None:
        with self.assertRaisesRegex(
            InputValidationError,
            r"input\.stages\[1\]\.design\.misspelled",
        ):
            self.build(
                {
                    "stages": [
                        {"index": 1, "design": {"misspelled": 3}},
                    ]
                }
            )

    def test_cartesian_product_preserves_dimension_order(self) -> None:
        points = self.build(
            {
                "total_parameters": {"p4_kpa": [1000, 1100]},
                "stages": [
                    {
                        "index": 1,
                        "design": {
                            "miu_stage": {
                                "lower": 0.3,
                                "upper": 0.5,
                                "step": 0.1,
                            }
                        },
                    }
                ],
            }
        )

        pairs = [
            (
                point["total_parameters"]["p4_kpa"],
                point["stages"][0]["design"]["miu_stage"],
            )
            for point in points
        ]
        self.assertEqual(
            pairs,
            [
                (1000, 0.3),
                (1000, 0.4),
                (1000, 0.5),
                (1100, 0.3),
                (1100, 0.4),
                (1100, 0.5),
            ],
        )

    def test_range_stops_before_unreachable_upper(self) -> None:
        points = self.build(
            {
                "total_parameters": {
                    "ratio": {"lower": 0.3, "upper": 0.55, "step": 0.1}
                }
            }
        )
        self.assertEqual(
            [point["total_parameters"]["ratio"] for point in points],
            [0.3, 0.4, 0.5],
        )

    def test_exact_limit_is_allowed_and_larger_grid_is_rejected(self) -> None:
        self.assertEqual(
            len(
                self.build(
                    {
                        "total_parameters": {
                            "p4_kpa": list(range(50)),
                            "ratio": [value / 10 for value in range(30)],
                        }
                    }
                )
            ),
            1500,
        )
        with self.assertRaises(GridSizeExceededError):
            self.build(
                {
                    "total_parameters": {
                        "p4_kpa": list(range(50)),
                        "ratio": [value / 10 for value in range(31)],
                    }
                }
            )

    def test_integer_range_keeps_integer_values(self) -> None:
        points = self.build(
            {
                "total_parameters": {
                    "p4_kpa": {"lower": 1000, "upper": 1200, "step": 100}
                }
            }
        )
        self.assertEqual(
            [point["total_parameters"]["p4_kpa"] for point in points],
            [1000, 1100, 1200],
        )
        self.assertTrue(
            all(type(point["total_parameters"]["p4_kpa"]) is int for point in points)
        )

    def test_invalid_choices_ranges_and_structural_fields_are_rejected(self) -> None:
        invalid_requests = [
            {"total_parameters": {"p4_kpa": []}},
            {"total_parameters": {"p4_kpa": {"lower": 1, "upper": 2, "step": 0}}},
            {"total_parameters": {"p4_kpa": {"lower": 2, "upper": 1, "step": 1}}},
            {"total_parameters": {"p4_kpa": [True]}},
            {"meta": {"version": [1, 2]}},
            {"stages": [{"index": 1}, {"index": 1}]},
        ]
        for request in invalid_requests:
            with self.subTest(request=request):
                with self.assertRaises(InputValidationError):
                    self.build(request)


if __name__ == "__main__":
    unittest.main()
