from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def input_contract_metadata(default_input_path: Path) -> dict[str, Any]:
    """Return a stable identity for the exact Evaluator input contract."""

    with default_input_path.open("r", encoding="utf-8-sig") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError("default_input.json root must be a JSON object")
    meta = payload.get("meta") or {}
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return {
        "format": meta.get("format"),
        "version": meta.get("version"),
        "sha256": hashlib.sha256(canonical).hexdigest(),
    }


def binary_fingerprint(binary_path: Path) -> dict[str, Any]:
    """Return the identity of the evaluated executable itself.

    The input contract hash cannot detect a replaced EXE, so release binding
    must carry the binary digest separately.
    """

    path = Path(binary_path)
    if not path.is_file():
        return {"sha256": None, "size_bytes": None, "exists": False}
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "sha256": digest.hexdigest(),
        "size_bytes": path.stat().st_size,
        "exists": True,
    }
