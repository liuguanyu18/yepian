from __future__ import annotations

from copy import deepcopy
import re
from typing import Any

from .evaluator_contract import normalize_evaluator_payload


_COMPRESSOR_FLOW_KEY = "compressor_mass_flow_kg_s"
_COMPRESSOR_FLOW_MENTION = re.compile(
    r"(?:压气机|compressor).{0,24}(?:流量|mass\s*flow)|"
    r"(?:流量|mass\s*flow).{0,24}(?:压气机|compressor)",
    re.IGNORECASE | re.DOTALL,
)


def normalize_fixed_input(fixed_input: dict[str, Any], input_text: str) -> dict[str, Any]:
    """Normalize model-produced input to the Windows evaluator contract.

    ``compressor_mass_flow_kg_s`` is a top-level evaluator field, not a member
    of ``total_parameters``.  It is also optional, so a value invented by the
    task parser must not silently become engineering input.
    """

    normalized = deepcopy(fixed_input)
    total_parameters = normalized.get("total_parameters")
    nested_value: Any = None
    if isinstance(total_parameters, dict):
        nested_value = total_parameters.pop(_COMPRESSOR_FLOW_KEY, None)

    if not _COMPRESSOR_FLOW_MENTION.search(input_text or ""):
        normalized.pop(_COMPRESSOR_FLOW_KEY, None)
        return normalize_evaluator_payload(normalized)

    if _COMPRESSOR_FLOW_KEY not in normalized and nested_value is not None:
        normalized[_COMPRESSOR_FLOW_KEY] = nested_value
    return normalize_evaluator_payload(normalized)


def assert_fixed_input_preserved(
    fixed_input: dict[str, Any],
    merged_payload: dict[str, Any],
) -> None:
    """Reject a merged evaluator payload that silently rewrites fixed input.

    ``THNLPostProcessor.build`` merges the proposal over the fixed input.  If a
    proposal names a key that the user pinned, the merged payload would carry
    the proposal value and the design task would silently change meaning.
    Every leaf supplied by the user must therefore survive the merge unchanged.
    """

    if not fixed_input:
        return
    expected_root = normalize_evaluator_payload(deepcopy(fixed_input))
    mismatches: list[dict[str, Any]] = []
    _collect_fixed_input_mismatches(expected_root, merged_payload, [], mismatches)
    if mismatches:
        details = ", ".join(
            f"{'.'.join(str(part) for part in item['path'])} ({item['reason']})"
            for item in mismatches[:5]
        )
        raise ValueError(
            f"FIXED_INPUT_MUTATION: proposal changed fixed engineering input: {details}"
        )


def _collect_fixed_input_mismatches(
    expected: Any,
    actual: Any,
    path: list[str | int],
    mismatches: list[dict[str, Any]],
) -> None:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            mismatches.append({"path": path, "reason": "missing object"})
            return
        for key, value in expected.items():
            if key not in actual:
                mismatches.append({"path": path + [key], "reason": "missing"})
            else:
                _collect_fixed_input_mismatches(value, actual[key], path + [key], mismatches)
        return

    if isinstance(expected, list):
        if not isinstance(actual, list):
            mismatches.append({"path": path, "reason": "missing list"})
            return
        indexed = _index_by_position_key(actual)
        for position, item in enumerate(expected):
            key = item.get("index") if isinstance(item, dict) else None
            if key is not None and indexed is not None:
                if key not in indexed:
                    mismatches.append({"path": path + [position], "reason": "missing"})
                    continue
                _collect_fixed_input_mismatches(item, indexed[key], path + [position], mismatches)
                continue
            if position >= len(actual):
                mismatches.append({"path": path + [position], "reason": "missing"})
                continue
            _collect_fixed_input_mismatches(item, actual[position], path + [position], mismatches)
        return

    if not _values_equal(expected, actual):
        mismatches.append({"path": path, "reason": "changed"})


def _index_by_position_key(items: list[Any]) -> dict[Any, Any] | None:
    if not items or not all(isinstance(item, dict) and "index" in item for item in items):
        return None
    index: dict[Any, Any] = {}
    for item in items:
        index[item["index"]] = item
    return index


def _values_equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return float(expected) == float(actual)
    return expected == actual
