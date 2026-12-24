from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

from modules import StopController
from subsystems.thnl.utils import read_json


class THNLStopController(StopController):
    def __init__(self, config: SimpleNamespace):
        self.config = config

    def should_stop(self, round_index: int, context: Dict[str, Any], **kwargs: Any) -> dict:
        entries = self._load_round_entries(context)
        observation_count = sum(int(entry.get("successful_result_count") or 0) for entry in entries)
        feasible_count = sum(int(entry.get("feasible_result_count") or 0) for entry in entries)
        if feasible_count >= self.config.max_feasible_results:
            return {
                "should_stop": True,
                "reason": f"Collected max_feasible_results={self.config.max_feasible_results}.",
                "final_result": self._final_result(context, entries, observation_count, feasible_count),
            }
        if self.config.min_observations_before_stop is not None and observation_count < self.config.min_observations_before_stop:
            self._save_checkpoint(context, round_index)
            return {"should_stop": False, "reason": f"Need at least {self.config.min_observations_before_stop} observations.", "final_result": {}}
        if round_index >= self.config.max_rounds:
            return {
                "should_stop": True,
                "reason": f"Reached max_rounds={self.config.max_rounds}.",
                "final_result": self._final_result(context, entries, observation_count, feasible_count),
            }
        if feasible_count < self.config.min_feasible_results:
            # K4 修复：可行解不足时也必须写 checkpoint，否则 resume 会把本轮
            # 当作未完成而重复 evaluate。checkpoint 字段不新增、不改变语义。
            self._save_checkpoint(context, round_index)
            return {
                "should_stop": False,
                "reason": f"Need at least {self.config.min_feasible_results} feasible recommendations before optional early stop.",
                "final_result": {},
            }
        self._save_checkpoint(context, round_index)
        return {"should_stop": False, "reason": "Continue to gather additional feasible turbine recommendations.", "final_result": {}}

    @staticmethod
    def _load_round_entries(context: Dict[str, Any]) -> List[Dict[str, Any]]:
        artifacts = context.get("artifacts") or {}
        path = artifacts.get("data_index") or context.get("data_index_address")
        if path is None or not Path(path).is_file():
            return []
        return list((read_json(Path(path)) or {}).get("rounds") or [])

    def _final_result(
        self,
        context: Dict[str, Any],
        entries: List[Dict[str, Any]],
        observation_count: int,
        feasible_count: int,
    ) -> dict:
        artifacts = context.get("artifacts") or {}
        task_path = artifacts.get("task") or context.get("task_address")
        task_payload = read_json(Path(task_path)) if task_path and Path(task_path).is_file() else {}
        return {
            "task_id": task_payload.get("task_id"),
            "observation_count": observation_count,
            "feasible_count": feasible_count,
            "feasible_results": [
                {
                    "candidate_id": entry.get("candidate_id"),
                    "evaluation_id": entry.get("evaluation_id"),
                    "result_index": result_index,
                }
                for entry in entries
                for result_index in entry.get("feasible_rows") or []
            ],
        }
