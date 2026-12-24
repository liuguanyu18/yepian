from __future__ import annotations

from pathlib import Path
import re
from typing import Optional

from pydantic import ValidationError

from integrations.pi import PiAgent
from subsystems.thnl.fixed_input import normalize_fixed_input
from subsystems.thnl.evaluator_contract import validate_candidate_definitions
from subsystems.thnl.prompts import THNL_TASK_OUTPUT_FORMAT, render_correction_prompt, render_prompt
from subsystems.thnl.schemas import THNLTaskPayload, TaskSpec
from subsystems.thnl.utils import extract_json_object, write_json


_NUMBER_PATTERN = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


def _expected_constraint_metrics(input_text: str) -> set[str]:
    """Return output metrics that must be present for explicit user constraints."""
    expected: set[str] = set()
    if "叶片高度" in input_text:
        expected.update({"Height_1", "Height_2"})
    if re.search(r"AN\s*[²2]", input_text, re.IGNORECASE):
        expected.add("AN2")
    if re.search(r"Ma\s*1|导叶出口马赫数", input_text, re.IGNORECASE):
        expected.add("Ma1")
    if re.search(r"Ma\s*2|动叶出口马赫数", input_text, re.IGNORECASE):
        expected.add("Ma2")
    return expected


def _normalize_and_validate_objective_rules(parsed: dict, input_text: str) -> None:
    """Canonicalize metric metadata and reject incomplete or mislabeled rules."""
    rules = (parsed.get("objective") or {}).get("rules") or []
    if not rules:
        raise ValueError(
            "objective.rules cannot be empty for an optimization task; "
            "convert the engineering constraints into executable rules."
        )

    canonical = {
        "Height_1": ("导叶叶片高度", "mm"),
        "Height_2": ("动叶叶片高度", "mm"),
        "AN2": ("AN²", "×10⁶"),
        "Ma1": ("导叶出口马赫数", "无量纲"),
        "Ma2": ("动叶出口马赫数", "无量纲"),
    }
    metrics: set[str] = set()
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        metric = str(rule.get("metric") or "")
        metrics.add(metric)
        if metric in canonical:
            rule["metric_raw_name"], rule["unit"] = canonical[metric]

    missing = _expected_constraint_metrics(input_text) - metrics
    if missing:
        raise ValueError(
            "The user's required constraints were not mapped to the correct Evaluator metrics; "
            f"missing: {', '.join(sorted(missing))}. Ma1 is stator-exit Mach and Ma2 is rotor-exit Mach."
        )


def _normalize_numeric_strings(value):
    """Convert numeric strings in fixed evaluator input to real JSON numbers."""
    if isinstance(value, dict):
        return {key: _normalize_numeric_strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_numeric_strings(item) for item in value]
    if isinstance(value, str) and _NUMBER_PATTERN.fullmatch(value.strip()):
        number = float(value)
        return int(number) if number.is_integer() else number
    return value


class THNLTaskParserModule:
    """Parse a user request into the task contract used by the optimization workflow."""

    def __init__(self, pi_agent: PiAgent):
        self.pi_agent = pi_agent

    def parse(
        self,
        input_text: str,
        knowledge_address: Optional[str] = None,
        output_path: Optional[Path] = None,
        max_retries: int = 3,
    ) -> TaskSpec:
        
        request_prompt = render_prompt(
            "task_parser",
            input_text=input_text,
            knowledge_address=knowledge_address or "",
        )
        request_prompt += """

[THNL Domain Defaults]
- When the user requests turbine optimization but does not explicitly list the
  variables, select exactly 10 safe one-stage design variables from the supplied
  parameter knowledge instead of returning an empty candidate_parameters array.
- Prefer these variables when applicable: n_rotating_rpm, lu_stage, w_stage,
  miu_stage, alf1_stage_deg, eff_stage, rm_stage, loss_sr, chord_s_mm, and
  chord_r_mm. Use their documented recommended bounds and one-based stage_index.
- A request for a feasible design always requires executable objective rules.
  Convert the user's engineering constraints into objective.rules; never start
  an optimization with both candidate_parameters and objective.rules empty.
- In a one-stage turbine request, an unqualified Chinese constraint such as
  "叶片高度不低于 10 mm" applies to both stator and rotor blade heights. Emit
  two required scalar rules: Height_1 >= 10 mm and Height_2 >= 10 mm. Never
  silently keep only one of them.
- Treat Ma1 and Ma2 as different physical locations. "导叶出口马赫数" must map
  to metric Ma1, while "动叶出口马赫数" must map to metric Ma2. Never use Ma2
  as an alias for a stator/guide-vane exit constraint.
- AN2 values use the ×10⁶ display convention: a user limit of 37×10⁶ must be
  emitted as upper=37 with unit="×10⁶"; do not multiply the JSON value again.
- Do not inspect the workspace or session. Return the requested JSON directly.
"""
        # Allowed paths
        self.pi_agent.clear_allowed_paths()
        if knowledge_address:
            self.pi_agent.set_allowed_paths([str(knowledge_address)])

        with self.pi_agent.conversation(no_tools=True) as conversation:
            raw_response = conversation.prompt(request_prompt)
            for attempt in range(max_retries + 1):
                try:
                    payload = extract_json_object(raw_response)
                    thnl_task = payload.get("thnl_task")
                    if not isinstance(thnl_task, dict):
                        raise ValueError("Task output must contain one thnl_task object.")
                    parsed = THNLTaskPayload.model_validate(thnl_task).model_dump()
                    parsed["fixed_input"] = normalize_fixed_input(
                        _normalize_numeric_strings(parsed.get("fixed_input") or {}),
                        input_text,
                    )
                    if not parsed.get("candidate_parameters"):
                        raise ValueError(
                            "candidate_parameters cannot be empty for an optimization task; "
                            "apply the THNL domain defaults and return design variables."
                        )
                    validate_candidate_definitions(parsed["candidate_parameters"])
                    _normalize_and_validate_objective_rules(parsed, input_text)
                    break
                except (TypeError, ValueError, ValidationError) as exc:
                    if attempt == max_retries:
                        raise ValueError(
                            f"THNL task parsing failed after {max_retries + 1} attempts. Last error: {exc}"
                        ) from exc
                    raw_response = conversation.prompt(
                        render_correction_prompt(
                            phase="task parsing",
                            error=str(exc),
                            output_format=THNL_TASK_OUTPUT_FORMAT,
                        )
                    )
            else:
                raise RuntimeError("Task parsing retry loop exited unexpectedly.")

        task = TaskSpec(
            input=input_text,
            task=parsed["input_summary"],
            metadata={
                "parser": "thnl_agent",
                "thnl_task": parsed,
                "knowledge_address": knowledge_address,
            },
        )
        if output_path is not None:
            write_json(output_path, {"task_id": task.task_id, "thnl_task": parsed})
        return task
