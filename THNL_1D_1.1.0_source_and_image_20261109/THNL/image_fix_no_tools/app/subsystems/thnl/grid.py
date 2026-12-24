from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR
from typing import Any


def estimate_grid_points(value: Any) -> int:
    """Estimate the evaluator's Cartesian expansion before submitting a job."""
    if isinstance(value, dict):
        if set(value) == {"lower", "upper", "step"}:
            lower = Decimal(str(value["lower"]))
            upper = Decimal(str(value["upper"]))
            step = Decimal(str(value["step"]))
            if step <= 0 or upper < lower:
                return 0
            return int(((upper - lower) / step).to_integral_value(rounding=ROUND_FLOOR)) + 1
        total = 1
        for item in value.values():
            total *= estimate_grid_points(item)
        return total
    if isinstance(value, list):
        if value and all(not isinstance(item, (dict, list)) for item in value):
            return len(value)
        total = 1
        for item in value:
            total *= estimate_grid_points(item)
        return total
    return 1


def require_grid_limit(payload: Any, limit: int = 1000) -> None:
    points = estimate_grid_points(payload)
    if points <= 0:
        raise ValueError("Grid ranges must have upper >= lower and step > 0.")
    if points > limit:
        raise ValueError(
            f"Expanded proposal contains {points} grid points, exceeding the {limit}-point evaluator limit. "
            "Use scalar values for more parameters or reduce list/range lengths, then recompute the Cartesian product."
        )
