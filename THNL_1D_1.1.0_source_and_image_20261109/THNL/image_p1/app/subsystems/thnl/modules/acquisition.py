from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Dict

from integrations.pi import PiAgent
from harness_prompts import context_policy
from modules import AcquisitionPolicyModule
from subsystems.thnl.grid import require_grid_limit
from subsystems.thnl.evaluator_contract import (
    normalize_evaluator_payload,
    validate_candidate_bounds,
)
from subsystems.thnl.fixed_input import assert_fixed_input_preserved
from subsystems.thnl.post import THNLPostProcessor
from subsystems.thnl.prompts import THNL_PARAMETER_OUTPUT_FORMAT, render_prompt
from utils import read_json, read_text_if_exists, to_json


class THNLAcquisitionPolicy(AcquisitionPolicyModule):
    """Generate the next proposal with history embedded directly in the prompt."""

    task_key = "thnl_task"
    label = "THNL"

    def __init__(self, pi_agent: PiAgent, max_retries: int = 3):
        super().__init__(pi_agent, max_retries=max_retries)
        self.render_prompt = render_prompt
        self.output_format = THNL_PARAMETER_OUTPUT_FORMAT
        self.post_processor = THNLPostProcessor()

    def _prompt_kwargs(
        self,
        *,
        belief_text: str,
        history_dir: Path,
        task_text: Any,
        task_payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        entries = self._indexed_round_entries(history_dir)
        belief_text = self._validated_belief(belief_text, entries)
        # p1：截断常数来自 Harness 的 tool_policy.json（context_policy），缺失时回退 8/8000/40000。
        policy = context_policy()
        history_parts = []
        for path in self._indexed_history_paths(history_dir, entries)[-policy["history_items"]:]:
            content = read_text_if_exists(path, max_chars=policy["item_chars"]).strip()
            if content:
                history_parts.append(f"### {path.name}\n{content}")
        history_text = "\n\n".join(history_parts) or "(no previous proposals)"
        return {
            "task_json": to_json({self.task_key: task_text}),
            "belief": belief_text or "(no evaluated belief yet)",
            "history_address": history_text[:policy["total_chars"]],
        }

    @staticmethod
    def _indexed_round_entries(history_dir: Path) -> list[Dict[str, Any]]:
        index_path = history_dir.parents[1] / "surrogate" / "data" / "index.json"
        payload = read_json(index_path) if index_path.is_file() else {}
        return sorted(
            list((payload or {}).get("rounds") or []),
            key=lambda item: int(item.get("round_index") or 0),
        )

    @staticmethod
    def _indexed_history_paths(
        history_dir: Path,
        entries: list[Dict[str, Any]],
    ) -> list[Path]:
        paths: list[Path] = []
        for entry in entries:
            round_index = int(entry.get("round_index") or 0)
            phase = str(entry.get("phase") or "")
            candidate_id = str(entry.get("candidate_id") or "")
            for path in sorted(history_dir.glob(f"round_{round_index:03d}_{phase}_*.json")):
                payload = read_json(path) or {}
                if str(payload.get("candidate_id") or "") == candidate_id:
                    paths.append(path)
                    break
        return paths

    @staticmethod
    def _validated_belief(
        belief_text: str,
        entries: list[Dict[str, Any]],
    ) -> str:
        if not entries:
            raise ValueError("Cannot acquire a new proposal without an indexed evaluated round.")
        latest = entries[-1]
        match = re.search(r"<!--\s*thnl-belief-meta:(\{.*?\})\s*-->", belief_text[:5000])
        if not match:
            raise ValueError("Belief metadata is missing; regenerate belief from the latest indexed round.")
        try:
            metadata = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise ValueError("Belief metadata is invalid JSON; regenerate belief.") from exc
        expected = {
            "round_index": int(latest.get("round_index") or 0),
            "candidate_id": latest.get("candidate_id"),
            "evaluation_id": latest.get("evaluation_id"),
            "data_file": latest.get("data_file"),
        }
        mismatched = [key for key, value in expected.items() if metadata.get(key) != value]
        if mismatched:
            raise ValueError(
                "Belief is not bound to the latest indexed evaluation; mismatched fields: "
                + ", ".join(mismatched)
            )
        return belief_text

    def _validate_data(
        self,
        recommended_data: Dict[str, Any],
        task_payload: Dict[str, Any],
    ) -> None:
        thnl_task = task_payload.get(self.task_key) or {}
        normalized_data = normalize_evaluator_payload(recommended_data)
        recommended_data.clear()
        recommended_data.update(normalized_data)
        fixed_input = thnl_task.get("fixed_input") or {}
        payload = normalize_evaluator_payload(
            self.post_processor.build(fixed_input, recommended_data)
        )
        # P0：提案不得覆盖用户在任务中固定的工程输入。
        assert_fixed_input_preserved(fixed_input, payload)
        validate_candidate_bounds(payload, thnl_task.get("candidate_parameters") or [])
        require_grid_limit(payload)
