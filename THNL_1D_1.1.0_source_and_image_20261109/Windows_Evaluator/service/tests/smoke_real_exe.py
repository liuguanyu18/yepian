from __future__ import annotations

import asyncio
import csv
import json
import sys
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import load_config
from app.evaluation_service import EvaluationService


async def main() -> int:
    """用真实 EXE 验证标量、列表、范围和 CSV 聚合的完整链路。"""

    config = load_config()
    parameters = {
        # 标量：所有执行点都使用这个值。
        "total_parameters": {
            "p4_kpa": 1080,
        },
        "stages": [
            {
                "index": 1,
                "design": {
                    # 两个显式候选值。
                    "n_rotating_rpm": [10400, 10500],
                    # 两个范围值：0.78、0.80。
                    "miu_stage": {
                        "lower": 0.78,
                        "upper": 0.80,
                        "step": 0.02,
                    },
                },
            }
        ],
    }

    service = EvaluationService(
        exe_path=config.exe_path,
        fixed_arguments=config.fixed_arguments,
        work_root=config.work_root,
        input_argument=config.input_argument,
        output_argument=config.output_argument,
        default_input_path=config.default_input_path,
        default_timeout_seconds=config.timeout_seconds,
        max_grid_points=config.max_grid_points,
        max_concurrent_executions=config.max_concurrent_executions,
        launch_via_cmd=config.launch_via_cmd,
        keep_failed_point_artifacts=config.keep_failed_point_artifacts,
    )

    response = await service.evaluate(parameters=parameters)
    print(json.dumps(response, ensure_ascii=False, indent=2))

    if not response.get("success"):
        return 1
    if response.get("total_points") != 4:
        print("Expected 4 Cartesian-product points.", file=sys.stderr)
        return 2

    csv_path = service.get_result_path(response["job_id"])
    with csv_path.open("r", encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    if len(rows) != 4 or any(
        row["message"] != "calculated" for row in rows
    ):
        print("Some real-EXE points did not succeed.", file=sys.stderr)
        return 3
    output_columns = [
        column for column in rows[0] if column.startswith("output.")
    ]
    if (
        not any(column.startswith("output.stages[1].") for column in output_columns)
        or any(not column.isascii() for column in output_columns)
        or any("(" in column or ")" in column for column in output_columns)
    ):
        print("Real-EXE output columns were not normalized.", file=sys.stderr)
        return 4

    print(f"CSV result: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
