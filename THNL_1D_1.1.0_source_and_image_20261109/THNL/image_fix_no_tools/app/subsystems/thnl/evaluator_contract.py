from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any


CONTRACT_PATH = Path(__file__).with_name("evaluator_default_input.json")
SAFE_MODEL_METADATA_KEYS = {"command", "reason", "explanation"}
RANGE_KEYS = {"lower", "upper", "step"}
_NUMBER_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


class EvaluatorContractError(ValueError):
    """Model output cannot be safely converted to the Evaluator contract."""


@lru_cache(maxsize=1)
def load_contract() -> dict[str, Any]:
    with CONTRACT_PATH.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise EvaluatorContractError("Evaluator contract root must be a JSON object.")
    return value


def contract_metadata() -> dict[str, Any]:
    contract = load_contract()
    canonical = json.dumps(
        contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    meta = contract.get("meta") or {}
    return {
        "format": meta.get("format"),
        "version": meta.get("version"),
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }


def normalize_evaluator_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a model-produced partial payload and validate every input path.

    Only known non-input commentary keys are discarded. Unknown engineering
    fields are rejected so a typo can never silently change an optimization.
    """

    if not isinstance(payload, dict):
        raise EvaluatorContractError("Evaluator payload must be a JSON object.")
    value = deepcopy(payload)
    for key in SAFE_MODEL_METADATA_KEYS:
        value.pop(key, None)

    total_parameters = value.get("total_parameters")
    if isinstance(total_parameters, dict) and "compressor_mass_flow_kg_s" in total_parameters:
        nested = total_parameters.pop("compressor_mass_flow_kg_s")
        existing = value.get("compressor_mass_flow_kg_s")
        if existing is not None and existing != nested:
            raise EvaluatorContractError(
                "Conflicting compressor_mass_flow_kg_s values at root and total_parameters."
            )
        value["compressor_mass_flow_kg_s"] = nested

    normalized = _normalize_object(value, load_contract(), path=())
    _validate_contract_identity(normalized)
    return normalized


def validate_candidate_bounds(
    payload: dict[str, Any], candidate_parameters: list[dict[str, Any]]
) -> None:
    """Reject recommendations outside the bounds accepted by the parsed task."""

    for parameter in candidate_parameters:
        name = str(parameter.get("name") or "")
        bounds = parameter.get("bounds") or {}
        if not name or not isinstance(bounds, dict):
            continue
        value = _lookup_candidate_value(payload, name)
        if value is None:
            continue
        numbers = _candidate_numbers(value, name)
        lower = bounds.get("lower")
        upper = bounds.get("upper")
        for number in numbers:
            if lower is not None and number < float(lower):
                raise EvaluatorContractError(
                    f"{name} value {number} is below task lower bound {lower}."
                )
            if upper is not None and number > float(upper):
                raise EvaluatorContractError(
                    f"{name} value {number} is above task upper bound {upper}."
                )


def validate_candidate_definitions(candidate_parameters: list[dict[str, Any]]) -> None:
    """Validate task-parser candidate paths and declared bounds against the contract."""

    if not isinstance(candidate_parameters, list):
        raise EvaluatorContractError("candidate_parameters must be a JSON array.")
    seen: set[str] = set()
    for parameter in candidate_parameters:
        name = str(parameter.get("name") or "")
        if not name:
            raise EvaluatorContractError("Every candidate parameter requires a name.")
        if name in seen:
            raise EvaluatorContractError(f"Duplicate candidate parameter: {name}.")
        seen.add(name)
        schema_value = _lookup_contract_value(name)
        if not _is_number(schema_value):
            raise EvaluatorContractError(
                f"Candidate parameter is not a numeric Evaluator field: {name}."
            )
        bounds = parameter.get("bounds")
        if not isinstance(bounds, dict) or set(bounds) != {"lower", "upper"}:
            raise EvaluatorContractError(
                f"{name} bounds must contain exactly lower and upper."
            )
        lower = _normalize_number(bounds["lower"], f"{name}.bounds.lower")
        upper = _normalize_number(bounds["upper"], f"{name}.bounds.upper")
        if lower > upper:
            raise EvaluatorContractError(f"{name} lower bound must not exceed upper bound.")


def _normalize_object(
    value: dict[str, Any], schema: dict[str, Any], path: tuple[str | int, ...]
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, item in value.items():
        field_path = (*path, key)
        if key not in schema:
            raise EvaluatorContractError(f"Unknown evaluator field: {_format_path(field_path)}")
        schema_value = schema[key]
        if key == "stages" and path == ():
            result[key] = _normalize_stages(item, schema_value)
        elif isinstance(schema_value, dict):
            if not isinstance(item, dict):
                raise EvaluatorContractError(
                    f"{_format_path(field_path)} must be a JSON object."
                )
            result[key] = _normalize_object(item, schema_value, field_path)
        elif isinstance(schema_value, list):
            raise EvaluatorContractError(
                f"{_format_path(field_path)} is structural and cannot be replaced."
            )
        else:
            result[key] = _normalize_leaf(item, schema_value, field_path)
    return result


def _normalize_stages(value: Any, schema_stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise EvaluatorContractError("input.stages must be a JSON array.")
    by_index = {stage["index"]: stage for stage in schema_stages}
    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for position, raw_stage in enumerate(value):
        if not isinstance(raw_stage, dict):
            raise EvaluatorContractError(f"input.stages[{position}] must be a JSON object.")
        stage = deepcopy(raw_stage)
        if "index" not in stage and position < len(schema_stages):
            stage["index"] = schema_stages[position]["index"]
        index = _normalize_number(stage.get("index"), f"input.stages[{position}].index")
        if type(index) is not int:
            raise EvaluatorContractError(f"input.stages[{position}].index must be an integer.")
        if index in seen:
            raise EvaluatorContractError(f"Duplicate stage index: {index}.")
        if index not in by_index:
            raise EvaluatorContractError(f"Unknown stage index: {index}.")
        seen.add(index)
        stage["index"] = index
        result.append(_normalize_object(stage, by_index[index], path=("stages", index)))
    return result


def _normalize_leaf(value: Any, schema_value: Any, path: tuple[str | int, ...]) -> Any:
    label = _format_path(path)
    if _is_number(schema_value):
        if isinstance(value, list):
            if not value:
                raise EvaluatorContractError(f"{label} candidate list cannot be empty.")
            return [_normalize_number(item, label) for item in value]
        if isinstance(value, dict):
            if set(value) != RANGE_KEYS:
                raise EvaluatorContractError(
                    f"{label} range must contain exactly lower, upper, and step."
                )
            normalized = {key: _normalize_number(value[key], f"{label}.{key}") for key in RANGE_KEYS}
            if normalized["step"] <= 0 or normalized["lower"] > normalized["upper"]:
                raise EvaluatorContractError(
                    f"{label} range requires step > 0 and lower <= upper."
                )
            return normalized
        return _normalize_number(value, label)
    if type(value) is not type(schema_value):
        raise EvaluatorContractError(f"{label} must have type {type(schema_value).__name__}.")
    return deepcopy(value)


def _normalize_number(value: Any, label: str) -> int | float:
    if isinstance(value, str) and _NUMBER_PATTERN.fullmatch(value.strip()):
        parsed = float(value)
        value = int(parsed) if parsed.is_integer() else parsed
    if not _is_number(value) or not math.isfinite(float(value)):
        raise EvaluatorContractError(f"{label} must be a finite number.")
    return value


def _validate_contract_identity(payload: dict[str, Any]) -> None:
    meta = payload.get("meta")
    if meta is None:
        return
    expected = contract_metadata()
    if meta.get("format") != expected["format"] or meta.get("version") != expected["version"]:
        raise EvaluatorContractError(
            "Evaluator contract identity mismatch: "
            f"expected {expected['format']} v{expected['version']}."
        )


def _lookup_candidate_value(payload: dict[str, Any], name: str) -> Any:
    match = re.fullmatch(r"stages\[(\d+)]\.(design|cooling)\.([A-Za-z0-9_]+)", name)
    if match:
        stage_index = int(match.group(1))
        for stage in payload.get("stages") or []:
            if stage.get("index") == stage_index:
                return (stage.get(match.group(2)) or {}).get(match.group(3))
        return None
    current: Any = payload
    for part in name.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _lookup_contract_value(name: str) -> Any:
    contract = load_contract()
    match = re.fullmatch(r"stages\[(\d+)]\.(design|cooling)\.([A-Za-z0-9_]+)", name)
    if match:
        stage_index = int(match.group(1))
        for stage in contract["stages"]:
            if stage["index"] == stage_index:
                group = stage.get(match.group(2)) or {}
                if match.group(3) not in group:
                    raise EvaluatorContractError(f"Unknown candidate parameter: {name}.")
                return group[match.group(3)]
        raise EvaluatorContractError(f"Unknown candidate stage index in: {name}.")
    current: Any = contract
    for part in name.split("."):
        if not isinstance(current, dict) or part not in current:
            raise EvaluatorContractError(f"Unknown candidate parameter: {name}.")
        current = current[part]
    return current


def _candidate_numbers(value: Any, name: str) -> list[float]:
    if isinstance(value, list):
        return [float(_normalize_number(item, name)) for item in value]
    if isinstance(value, dict) and set(value) == RANGE_KEYS:
        return [float(_normalize_number(value["lower"], name)), float(_normalize_number(value["upper"], name))]
    return [float(_normalize_number(value, name))]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _format_path(path: tuple[str | int, ...]) -> str:
    result = "input"
    for part in path:
        result += f"[{part}]" if isinstance(part, int) else f".{part}"
    return result
