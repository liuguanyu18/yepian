from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .output_metrics import map_output_metric


@dataclass(slots=True)
class PointRecord:
    """一个实际执行点写入 CSV 所需的全部信息。"""

    point_index: int
    input_data: dict[str, Any]
    output_data: dict[str, Any] | None
    status: str
    message: str


def write_result_csv(csv_path: Path, records: list[PointRecord]) -> None:
    """把同一个 job 的所有执行点写入一份 CSV。

    CSV 列由所有行字段的有序并集组成。这样某个成功结果多出字段时，
    其他行仍会保留相同表头，对应单元格自动留空。
    """

    flattened_inputs: list[dict[str, Any]] = []
    flattened_outputs: list[dict[str, Any]] = []
    input_columns: list[str] = []
    output_columns: list[str] = []
    seen_input_columns: set[str] = set()
    seen_output_columns: set[str] = set()

    for record in records:
        stage_indexes = [
            stage.get("index", position + 1)
            for position, stage in enumerate(record.input_data.get("stages", []))
            if isinstance(stage, dict)
        ]
        flat_input = flatten_data(record.input_data, prefix="input")
        flat_output = (
            flatten_output_data(
                record.output_data,
                result_stage_indexes=stage_indexes,
            )
            if record.output_data is not None
            else {}
        )
        flattened_inputs.append(flat_input)
        flattened_outputs.append(flat_output)
        _append_new_columns(input_columns, seen_input_columns, flat_input)
        _append_new_columns(output_columns, seen_output_columns, flat_output)

    fieldnames = [
        "point_index",
        *input_columns,
        *output_columns,
        "message",
    ]

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        for record, flat_input, flat_output in zip(
            records,
            flattened_inputs,
            flattened_outputs,
        ):
            row: dict[str, Any] = {"point_index": record.point_index}
            row.update(flat_input)
            row.update(flat_output)
            row.update(
                {
                    "message": record.message,
                }
            )
            writer.writerow(row)


def flatten_data(
    data: Any,
    *,
    prefix: str,
    result_stage_indexes: list[int] | None = None,
) -> dict[str, Any]:
    """把嵌套 JSON 展平成适合 CSV 表头的路径。

    输入 stages 使用其真实 index，例如 input.stages[2]。
    标准化后的 output.stages 按数组位置与输入级对应，从而得到相同的级编号。
    """

    flattened: dict[str, Any] = {}

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict):
            if not value:
                flattened[path] = "{}"
                return
            for key, child in value.items():
                visit(child, f"{path}.{key}")
            return

        if isinstance(value, list):
            if not value:
                flattened[path] = "[]"
                return
            for position, child in enumerate(value):
                if path == "input.stages" and isinstance(child, dict):
                    label = child.get("index", position + 1)
                elif path == "output.stages" and result_stage_indexes:
                    label = (
                        result_stage_indexes[position]
                        if position < len(result_stage_indexes)
                        else position + 1
                    )
                else:
                    label = position
                visit(child, f"{path}[{label}]")
            return

        # None 写成空单元格；复杂的意外值用 JSON 字符串兜底。
        if value is None:
            flattened[path] = ""
        elif isinstance(value, (str, int, float, bool)):
            flattened[path] = value
        else:
            flattened[path] = json.dumps(value, ensure_ascii=False)

    visit(data, prefix)
    return flattened


def flatten_output_data(
    output_data: dict[str, Any],
    *,
    result_stage_indexes: list[int],
) -> dict[str, Any]:
    """只展平 EXE 的逐级结果，并转换为稳定的英文指标名。

    result.json 顶层的 meta、字段来源和总览不会进入最终 CSV。各级结果会改名
    为 stages；映射表未提到的纯英文字段保持原名。
    """

    raw_stages = output_data.get("各级结果")
    if not isinstance(raw_stages, list):
        return {}

    normalized_stages: list[Any] = []
    for raw_stage in raw_stages:
        if not isinstance(raw_stage, dict):
            normalized_stages.append(raw_stage)
            continue

        normalized_stage: dict[str, Any] = {}
        for source_name, value in raw_stage.items():
            target_name, normalized_value = map_output_metric(source_name, value)
            if target_name in normalized_stage:
                raise ValueError(
                    "Output metric mapping produced duplicate field "
                    f"{target_name!r}."
                )
            normalized_stage[target_name] = normalized_value
        normalized_stages.append(normalized_stage)

    return flatten_data(
        {"stages": normalized_stages},
        prefix="output",
        result_stage_indexes=result_stage_indexes,
    )


def _append_new_columns(
    ordered_columns: list[str],
    seen_columns: set[str],
    row: dict[str, Any],
) -> None:
    for column in row:
        if column not in seen_columns:
            seen_columns.add(column)
            ordered_columns.append(column)
