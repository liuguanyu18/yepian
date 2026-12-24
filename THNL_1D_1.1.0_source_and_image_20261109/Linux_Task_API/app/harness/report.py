"""候选补丁的可复现报告。

每个候选（无论 ACCEPTED / REJECTED / FAILED / BLOCKED）都落一份 JSON：
补丁原文、基线树哈希与候选树哈希、两侧完整评估结果、判定明细、密封集指纹。
报告只追加、不覆盖同名事务，供人工复核与审计抽样。
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

REPORT_SCHEMA = "thnl.harness.candidate-report.v1"
REPORT_DIR = "reports"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CandidateReportWriter:
    def __init__(self, root: Path, *, sealed: dict[str, Any] | None = None, repeats: int = 3):
        self.root = Path(root)
        self.directory = self.root / REPORT_DIR
        self.sealed = dict(sealed or {})
        self.repeats = repeats

    # ------------------------------------------------------------------ 写
    def write(self, **payload: Any) -> dict[str, Any]:
        self.directory.mkdir(parents=True, exist_ok=True)
        transaction_id = str(payload.get("transaction_id") or "").strip()
        if not transaction_id:
            raise ValueError("candidate report requires transaction_id")
        patch = payload.get("patch")
        baseline = payload.get("baseline")
        candidate = payload.get("candidate")
        verdict = payload.get("verdict")
        record: dict[str, Any] = {
            "schema": REPORT_SCHEMA,
            "transaction_id": transaction_id,
            "status": str(payload.get("status") or "UNKNOWN"),
            "recorded_at": _utc_now(),
            "generator": "app/harness/decision.GuardAwareController",
            "versions": {
                "before": payload.get("version_before"),
                "after": payload.get("version_after"),
            },
            "harness": {
                "tree_sha256_before": payload.get("tree_before"),
                "tree_sha256_after": payload.get("tree_after"),
                "tree_changed": payload.get("tree_before") != payload.get("tree_after"),
            },
            "sealed": dict(self.sealed),
            "patch": None
            if patch is None
            else {**patch.to_dict(), "patch_hash": patch.content_hash},
            "verdict": None if verdict is None else verdict.to_dict(),
            "evaluation": {
                "baseline": None if baseline is None else baseline.to_dict(),
                "candidate": None if candidate is None else candidate.to_dict(),
            },
            "fault_point": payload.get("fault_point"),
            "error": payload.get("error"),
            "reproduce": {
                "method": "POST /api/v1/governance/harness/patches",
                "headers": {"X-THNL-RSI-Token": "<管理员令牌>"},
                "payload": None if patch is None else patch.to_dict(),
                "repeats": self.repeats,
                "note": "同一补丁、同一密封集、同一基线版本重复提交应得到同一 verdict 与树哈希",
            },
        }
        target = self.directory / f"{transaction_id}.json"
        temporary = target.with_name(f".{target.name}.staged-{os.getpid()}")
        temporary.write_text(
            json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, target)
        return record

    # ------------------------------------------------------------------ 读
    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.directory.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for path in self.directory.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            verdict = data.get("verdict") or {}
            records.append(
                {
                    "transaction_id": data.get("transaction_id"),
                    "status": data.get("status"),
                    "recorded_at": data.get("recorded_at"),
                    "patch_id": (data.get("patch") or {}).get("patch_id"),
                    "accepted": bool(verdict.get("accepted")),
                    "improvements": list(verdict.get("improvements") or []),
                    "guards_failed": list(verdict.get("guards_failed") or []),
                }
            )
        records.sort(key=lambda item: str(item.get("recorded_at") or ""), reverse=True)
        return records[: max(0, int(limit))]

    def load(self, transaction_id: str) -> dict[str, Any]:
        safe = str(transaction_id or "").strip()
        if not safe or "/" in safe or "\\" in safe or ".." in safe:
            raise KeyError(f"unknown candidate report: {transaction_id}")
        path = self.directory / f"{safe}.json"
        if not path.is_file():
            raise KeyError(f"unknown candidate report: {transaction_id}")
        return json.loads(path.read_text(encoding="utf-8"))
