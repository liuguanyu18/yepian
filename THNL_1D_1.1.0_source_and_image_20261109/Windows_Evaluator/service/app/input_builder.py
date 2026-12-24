from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from itertools import product
from json import JSONDecodeError
from pathlib import Path
from typing import Any

from .errors import (
    DefaultInputInvalidError,
    GridSizeExceededError,
    InputValidationError,
)


PathPart = str | int
RANGE_KEYS = {"lower", "upper", "step"}


@dataclass(frozen=True)
class _Dimension:
    """参数网格中的一个维度，例如三个候选转速。"""

    path: tuple[PathPart, ...]
    values: list[int | float]


def build_input_grid(
    *,
    default_input_path: Path,
    overrides: dict[str, Any],
    max_grid_points: int,
) -> list[dict[str, Any]]:
    """校验局部请求、补默认值，并展开为 EXE 可直接读取的完整 JSON 列表。

    默认模板有两个用途：提供缺失值，以及限定调用方可以提交哪些字段。
    返回列表中的每一项都是一个具体执行点，不再包含列表或范围对象。
    """

    default_input = _read_default_input(default_input_path)
    merged = merge_with_defaults(
        default_input=default_input,
        overrides=overrides,
    )
    dimensions: list[_Dimension] = []
    _collect_dimensions(
        default_value=default_input,
        merged_value=merged,
        path=(),
        dimensions=dimensions,
        max_grid_points=max_grid_points,
    )

    point_count = 1
    for dimension in dimensions:
        point_count *= len(dimension.values)
        if point_count > max_grid_points:
            raise GridSizeExceededError(
                f"Expanded grid has {point_count} points, "
                f"which exceeds max_grid_points={max_grid_points}."
            )

    if not dimensions:
        return [merged]

    points: list[dict[str, Any]] = []
    for combination in product(*(item.values for item in dimensions)):
        point = copy.deepcopy(merged)
        for dimension, concrete_value in zip(dimensions, combination):
            _set_path(point, dimension.path, concrete_value)
        points.append(point)
    return points


def merge_with_defaults(
    *,
    default_input: dict[str, Any],
    overrides: dict[str, Any],
) -> dict[str, Any]:
    """按默认模板递归合并，并拒绝模板中不存在的字段。

    stages 是唯一的结构数组，按每个元素的 index 匹配。普通数值叶子
    可以暂时保留为列表或范围，之后由 build_input_grid 展开。
    """

    if not isinstance(overrides, dict):
        raise InputValidationError("Request body root must be a JSON object.")

    _validate_default_structure(default_input)
    merged = copy.deepcopy(default_input)
    _merge_object(
        target=merged,
        schema=default_input,
        overrides=overrides,
        path=(),
    )
    return merged


def _read_default_input(default_input_path: Path) -> dict[str, Any]:
    """读取 default_input.json，并确认根节点是 JSON object。"""

    try:
        with default_input_path.open("r", encoding="utf-8-sig") as file:
            data = json.load(file)
    except FileNotFoundError as error:
        raise DefaultInputInvalidError(
            f"Default input JSON not found: {default_input_path}"
        ) from error
    except JSONDecodeError as error:
        raise DefaultInputInvalidError(
            f"Default input JSON is invalid: {default_input_path}; {error}"
        ) from error
    except OSError as error:
        raise DefaultInputInvalidError(
            f"Default input JSON cannot be read: {default_input_path}; {error}"
        ) from error

    if not isinstance(data, dict):
        raise DefaultInputInvalidError(
            f"Default input JSON root must be an object: {default_input_path}"
        )
    return data


def _validate_default_structure(default_input: dict[str, Any]) -> None:
    """确认默认模板的级结构自洽，避免请求在错误模板上运行。"""

    stages = default_input.get("stages")
    stage_count = default_input.get("stage_count")
    if not isinstance(stages, list) or not all(isinstance(item, dict) for item in stages):
        raise DefaultInputInvalidError("default_input.json stages must be a list of objects.")
    if type(stage_count) is not int or stage_count != len(stages):
        raise DefaultInputInvalidError(
            "default_input.json stage_count must equal the number of stages."
        )

    indexes = [item.get("index") for item in stages]
    if any(type(index) is not int for index in indexes) or len(set(indexes)) != len(indexes):
        raise DefaultInputInvalidError(
            "Every default stage must have a unique integer index."
        )


def _merge_object(
    *,
    target: dict[str, Any],
    schema: dict[str, Any],
    overrides: dict[str, Any],
    path: tuple[PathPart, ...],
) -> None:
    for key, value in overrides.items():
        field_path = (*path, key)
        if key not in schema:
            raise InputValidationError(
                f"Unknown input field: {_format_path(field_path)}"
            )

        default_value = schema[key]
        if field_path == ("stages",):
            _merge_stages(
                target=target,
                default_stages=default_value,
                stage_overrides=value,
            )
        elif field_path == ("stage_count",):
            # 级数由默认模板的 stages 结构决定。调用方即使传入错误类型或其他
            # 数值也直接忽略，最终完整 input.json 始终保留模板中的 stage_count。
            continue
        elif isinstance(default_value, dict):
            if not isinstance(value, dict):
                raise InputValidationError(
                    f"{_format_path(field_path)} must be a JSON object."
                )
            _merge_object(
                target=target[key],
                schema=default_value,
                overrides=value,
                path=field_path,
            )
        elif isinstance(default_value, list):
            raise InputValidationError(
                f"{_format_path(field_path)} is a structural list and cannot be replaced."
            )
        else:
            target[key] = _validate_leaf_override(
                default_value=default_value,
                value=value,
                path=field_path,
            )


def _merge_stages(
    *,
    target: dict[str, Any],
    default_stages: Any,
    stage_overrides: Any,
) -> None:
    if not isinstance(stage_overrides, list):
        raise InputValidationError("input.stages must be a JSON array.")

    default_by_index = {stage["index"]: stage for stage in default_stages}
    target_by_index = {stage["index"]: stage for stage in target["stages"]}
    seen_indexes: set[int] = set()

    for position, override in enumerate(stage_overrides):
        item_path = f"input.stages[{position}]"
        if not isinstance(override, dict):
            raise InputValidationError(f"{item_path} must be a JSON object.")
        if "index" not in override:
            raise InputValidationError(f"{item_path}.index is required.")

        index = override["index"]
        if type(index) is not int:
            raise InputValidationError(f"{item_path}.index must be an integer.")
        if index in seen_indexes:
            raise InputValidationError(f"Duplicate stage index: {index}.")
        if index not in default_by_index:
            raise InputValidationError(
                f"Unknown stage index {index}; it is not present in default_input.json."
            )
        seen_indexes.add(index)

        # index 只负责定位默认级，不允许被修改，也不作为可变参数展开。
        stage_fields = {key: value for key, value in override.items() if key != "index"}
        _merge_object(
            target=target_by_index[index],
            schema=default_by_index[index],
            overrides=stage_fields,
            path=("stages", index),
        )


def _validate_leaf_override(
    *,
    default_value: Any,
    value: Any,
    path: tuple[PathPart, ...],
) -> Any:
    formatted_path = _format_path(path)
    numeric_default = _is_number(default_value)
    protected = _is_protected_path(path)

    if isinstance(value, list):
        if protected or not numeric_default:
            raise InputValidationError(
                f"{formatted_path} does not allow a list of candidate values."
            )
        if not value:
            raise InputValidationError(f"{formatted_path} candidate list cannot be empty.")
        for item in value:
            if not _is_finite_number(item):
                raise InputValidationError(
                    f"Every value in {formatted_path} must be a finite number."
                )
        return copy.deepcopy(value)

    if isinstance(value, dict):
        if protected or not numeric_default:
            raise InputValidationError(f"{formatted_path} does not allow a range.")
        _parse_range(value=value, path=path)
        return copy.deepcopy(value)

    if numeric_default:
        if not _is_finite_number(value):
            raise InputValidationError(f"{formatted_path} must be a finite number.")
        return value

    if type(value) is not type(default_value):
        raise InputValidationError(
            f"{formatted_path} must have type {type(default_value).__name__}."
        )
    return copy.deepcopy(value)


def _collect_dimensions(
    *,
    default_value: Any,
    merged_value: Any,
    path: tuple[PathPart, ...],
    dimensions: list[_Dimension],
    max_grid_points: int,
) -> None:
    if isinstance(default_value, dict):
        for key in default_value:
            _collect_dimensions(
                default_value=default_value[key],
                merged_value=merged_value[key],
                path=(*path, key),
                dimensions=dimensions,
                max_grid_points=max_grid_points,
            )
        return

    if isinstance(default_value, list):
        for position, default_item in enumerate(default_value):
            path_part: PathPart = (
                default_item["index"]
                if path == ("stages",) and isinstance(default_item, dict)
                else position
            )
            _collect_dimensions(
                default_value=default_item,
                merged_value=merged_value[position],
                path=(*path, path_part),
                dimensions=dimensions,
                max_grid_points=max_grid_points,
            )
        return

    if isinstance(merged_value, list):
        if len(merged_value) > max_grid_points:
            raise GridSizeExceededError(
                f"{_format_path(path)} has {len(merged_value)} candidates, "
                f"which exceeds max_grid_points={max_grid_points}."
            )
        dimensions.append(_Dimension(path=path, values=copy.deepcopy(merged_value)))
    elif isinstance(merged_value, dict):
        dimensions.append(
            _Dimension(
                path=path,
                values=_expand_range(
                    value=merged_value,
                    path=path,
                    max_grid_points=max_grid_points,
                    default_value=default_value,
                ),
            )
        )


def _parse_range(
    *,
    value: dict[str, Any],
    path: tuple[PathPart, ...],
) -> tuple[Decimal, Decimal, Decimal]:
    formatted_path = _format_path(path)
    if set(value) != RANGE_KEYS:
        raise InputValidationError(
            f"{formatted_path} range must contain exactly lower, upper, and step."
        )
    if not all(_is_finite_number(value[key]) for key in RANGE_KEYS):
        raise InputValidationError(
            f"{formatted_path} range values must be finite numbers."
        )

    try:
        lower = Decimal(str(value["lower"]))
        upper = Decimal(str(value["upper"]))
        step = Decimal(str(value["step"]))
    except InvalidOperation as error:
        raise InputValidationError(f"{formatted_path} contains an invalid number.") from error

    if step <= 0:
        raise InputValidationError(f"{formatted_path}.step must be greater than 0.")
    if lower > upper:
        raise InputValidationError(
            f"{formatted_path}.lower must be less than or equal to upper."
        )
    return lower, upper, step


def _expand_range(
    *,
    value: dict[str, Any],
    path: tuple[PathPart, ...],
    max_grid_points: int,
    default_value: int | float,
) -> list[int | float]:
    lower, upper, step = _parse_range(value=value, path=path)
    count = int(((upper - lower) / step).to_integral_value(rounding=ROUND_FLOOR)) + 1
    if count > max_grid_points:
        raise GridSizeExceededError(
            f"{_format_path(path)} range expands to {count} values, "
            f"which exceeds max_grid_points={max_grid_points}."
        )

    prefer_float = type(default_value) is float
    values: list[int | float] = []
    for index in range(count):
        number = lower + step * index
        if prefer_float or number != number.to_integral_value():
            values.append(float(number))
        else:
            values.append(int(number))
    return values


def _set_path(data: Any, path: tuple[PathPart, ...], value: Any) -> None:
    current = data
    traversed: tuple[PathPart, ...] = ()
    for part in path[:-1]:
        if isinstance(current, list):
            if traversed == ("stages",):
                current = next(item for item in current if item["index"] == part)
            else:
                current = current[part]
        else:
            current = current[part]
        traversed = (*traversed, part)

    final = path[-1]
    if isinstance(current, list):
        current[final] = value
    else:
        current[final] = value


def _is_protected_path(path: tuple[PathPart, ...]) -> bool:
    return (
        bool(path)
        and (
            path[0] == "meta"
            or path == ("stage_count",)
            or path[-1] in {"index", "name"}
        )
    )


def _is_number(value: Any) -> bool:
    return type(value) in (int, float)


def _is_finite_number(value: Any) -> bool:
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def _format_path(path: tuple[PathPart, ...]) -> str:
    text = "input"
    for part in path:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}"
    return text
