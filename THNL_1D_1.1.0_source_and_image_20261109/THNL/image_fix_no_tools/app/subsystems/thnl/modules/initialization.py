from __future__ import annotations

import re
from typing import Any, Dict
from uuid import uuid4

from integrations.pi import PiAgent
from modules import InitializationModule
from subsystems.thnl.grid import require_grid_limit
from subsystems.thnl.evaluator_contract import (
    normalize_evaluator_payload,
    validate_candidate_bounds,
)
from subsystems.thnl.post import THNLPostProcessor
from subsystems.thnl.prompts import THNL_PARAMETER_OUTPUT_FORMAT, render_prompt
from utils import extract_json_object


class THNLInitializationModule(InitializationModule):
    task_key = "thnl_task"
    label = "THNL"

    def __init__(self, pi_agent: PiAgent, max_retries: int = 3):
        super().__init__(pi_agent, max_retries=max_retries)
        self.render_prompt = render_prompt
        self.output_format = THNL_PARAMETER_OUTPUT_FORMAT
        self.post_processor = THNLPostProcessor()

    def _build_payload(self, raw_response: str, task_payload: Dict[str, Any]) -> Dict[str, Any]:
        recommended_data = normalize_evaluator_payload(extract_json_object(raw_response))
        reason = self._extract_reason(raw_response)
        thnl_task = task_payload.get(self.task_key) or {}
        payload = normalize_evaluator_payload(
            self.post_processor.build(thnl_task.get("fixed_input") or {}, recommended_data)
        )
        validate_candidate_bounds(payload, thnl_task.get("candidate_parameters") or [])
        require_grid_limit(payload)
        return {"candidate_id": f"cand_{uuid4().hex[:12]}", "reason": reason, "data": recommended_data}

    @staticmethod
    def _extract_reason(raw_response: str) -> str:
        positions = [position for position in (raw_response.find("```"), raw_response.find("{")) if position >= 0]
        reason_text = raw_response[: min(positions)] if positions else ""
        return re.sub(r"^\s*reason\s*[:：\-]?\s*", "", reason_text, count=1, flags=re.IGNORECASE).strip()
