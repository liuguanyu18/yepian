from __future__ import annotations

from typing import Any

import requests


def evaluate_contract_response(
    response: dict[str, Any],
    *,
    expected_format: str,
    expected_version: int,
    expected_sha256: str,
    expected_exe_sha256: str = "",
) -> dict[str, Any]:
    actual = {
        "format": response.get("input_contract_format"),
        "version": response.get("input_contract_version"),
        "sha256": str(response.get("input_contract_sha256") or "").lower(),
    }
    expected = {
        "format": expected_format,
        "version": expected_version,
        "sha256": expected_sha256.lower(),
    }
    mismatched = [key for key in expected if actual[key] != expected[key]]

    # 输入模板指纹不覆盖闭源 EXE 二进制；两者都校验才能发现被替换的评估器。
    actual_exe = str(response.get("exe_sha256") or "").lower()
    expected_exe = str(expected_exe_sha256 or "").strip().lower()
    exe_mismatched = bool(expected_exe) and actual_exe != expected_exe
    return {
        "compatible": not mismatched and not exe_mismatched,
        "expected": expected,
        "actual": actual,
        "mismatched": mismatched,
        "evaluator_binary": {
            "expected": expected_exe or None,
            "actual": actual_exe or None,
            "mismatched": exe_mismatched,
        },
    }


def check_evaluator_contract(
    base_url: str,
    *,
    expected_format: str,
    expected_version: int,
    expected_sha256: str,
    expected_exe_sha256: str = "",
    timeout: float = 5,
) -> dict[str, Any]:
    result: dict[str, Any] = {"reachable": False, "base_url": base_url}
    try:
        response = requests.get(f"{base_url.rstrip('/')}/health", timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        result["reachable"] = True
        result["response"] = payload
        result["contract"] = evaluate_contract_response(
            payload,
            expected_format=expected_format,
            expected_version=expected_version,
            expected_sha256=expected_sha256,
            expected_exe_sha256=expected_exe_sha256,
        )
    except Exception as exc:
        result["error"] = str(exc)
        result["contract"] = {"compatible": False}
    return result


def require_compatible_evaluator_contract(result: dict[str, Any]) -> None:
    if not result.get("reachable"):
        raise RuntimeError(f"Windows Evaluator is unreachable: {result.get('error', 'unknown error')}")
    contract = result.get("contract") or {}
    if not contract.get("compatible"):
        raise RuntimeError(
            "Windows Evaluator input contract does not match this THNL release; "
            f"mismatched={contract.get('mismatched', ['unknown'])}, "
            f"expected={contract.get('expected')}, actual={contract.get('actual')}"
        )
