from __future__ import annotations

from pathlib import Path
from textwrap import dedent
from typing import Any

from prompts import WORKFLOWS, render, render_correction_prompt
from harness_prompts import prompt_text


PARAMETER_RECOMMENDATION_SKILL_TEXT = (Path(__file__).resolve().parent / "knowledge" / "parameter_recommendation_skill.md").read_text(encoding="utf-8")
OUTPUT_METRIC_MAPPING_TEXT = (Path(__file__).resolve().parent / "knowledge" / "output_metric_mapping.md").read_text(encoding="utf-8")


THNL_TASK_OUTPUT_FORMAT = r'''
{
  "thnl_task": {
    "input_summary": "<concise summary of the user's design and optimization request>",
    "candidate_parameters": [
      {
        "name": "<POST parameter path from the parameter knowledge, with a one-based stage index when applicable>",
        "raw_name": "<parameter name written by the user>",
        "stage_index": "<one-based physical stage index when applicable>",
        "bounds": {"lower": "<user-specified lower bound>", "upper": "<user-specified upper bound>"},
        "priority": "<1 for primary or 2 for secondary>"
      }
    ],
    "fixed_input": {
      "stage_count": "<explicitly fixed stage count>",
      "stages": [
        {
          "cooling": {
            "<fixed cooling POST key>": "<normalized fixed value>"
          },
          "design": {
            "<fixed design POST key>": "<normalized fixed value>"
          }
        }
      ],
      "total_parameters": {
        "<fixed total-parameter POST key>": "<normalized fixed value>"
      }
    },
    "notes": [
      {
        "level": "<info, warning, or error>",
        "message": "<execution-relevant note>",
        "scope": "<task, fixed_input, candidate_parameters, or objective>"
      }
    ],
    "objective": {
      "rules": [
        {
          "type": "scalar",
          "metric": "<standard 指标键名 from the output metric knowledge>",
          "metric_raw_name": "<metric name written by the user>",
          "lower": "<required lower limit or null>", "upper": "<required upper limit or null>",
          "required": "<true unless the user says the rule is optional>",
          "unit": "<metric unit or null>",
          "weight": "<relative rule weight>"
        },
        {
          "type": "expression",
          "metric": [
            "output.stages[n].Height_1",
            "input.stages[n].design.chord_s_mm"
          ],
          "expression": "{output.stages[n].Height_1} / {input.stages[n].design.chord_s_mm}",
          "metric_raw_name": "涡轮导叶高度/涡轮导叶弦长",
          "lower": 1, "upper": 3,
          "required": true,
          "unit": null,
          "weight": 1.0
        }
      ]
    },
    "unresolved_items": [
      {
        "raw_text": "<unresolved source text>",
        "reason": "<why it cannot be resolved safely>",
        "suggested_action": "<information needed to resolve it>"
      }
    ]
  }
}
'''.strip()


THNL_PARAMETER_OUTPUT_FORMAT = r'''
Reason: <concise engineering reason for the selected parameter values>
```json
{
  "meta": {
    "format": "<required evaluator format name>",
    "version": "<required integer format version>"
  },
  "total_parameters": {
    "<recommended total-parameter POST key>": "<number, numeric list, or lower/upper/step range object>"
  },
  "stages": [
    {
      "index": "<one-based stage index>",
      "name": "<stage name using the Stage_01 pattern>",
      "design": {
        "<recommended design POST key>": "<number, numeric list, or lower/upper/step range object>"
      },
      "cooling": {
        "<recommended cooling POST key>": "<number, numeric list, or lower/upper/step range object>"
      }
    }
  ]
}
```
'''.strip()


_DEFAULT_INSTRUCTIONS = {
    "task_parser": dedent(
        """
        Convert a natural-language turbine design and optimization request into the required task contract.

        Parameter knowledge:
        {parameter_knowledge}

        Output metric knowledge:
        {output_metric_knowledge}

        Requirements:
        - Replace every English placeholder in the output format with task data, or omit an optional item that the request does not provide.
        - Record explicit user values in fixed_input and parameters to explore in candidate_parameters.
        - Use only 参数键名 from the parameter knowledge in JSON; never use 字段路径 as a JSON name.
        - Use one-based stage paths such as stages[1].design.w_stage.
        - Preserve only user-specified candidate bounds; never copy recommended knowledge ranges into the task.
        - Keep each lower/upper bounds object on one physical JSON line and normalize fixed values to the POST-key units.
        - Use type scalar for one standard 指标键名 and type expression for arithmetic over multiple values.
        - The scalar and expression objects in the output format are alternatives; emit only rules required by the user.
        - Expression metrics may use output.stages[n].<指标键名> or input.<POST parameter path>, with [n] for the current one-based stage.
        - Example: '涡轮导叶高度/涡轮导叶弦长范围在1-3' maps to output.stages[n].Height_1 and input.stages[n].design.chord_s_mm, expression {{output.stages[n].Height_1}} / {{input.stages[n].design.chord_s_mm}}, lower 1, and upper 3.
        - Every expression placeholder must exactly match one metric-list entry; include no unused entry.
        - Do not guess unresolved parameter mappings or incomplete objective conditions.
        - Return exactly one JSON object without markdown.
        """
    ).strip(),
    "initialization": dedent(
        """
        Generate a compact batch of initial turbine-design parameter proposals that forms the initial evaluation dataset. Choose only task candidate_parameters; the evaluator consumes the POST-shaped format and returns CSV results.

        Parameter knowledge:
        {parameter_knowledge}

        Requirements:
        - Return one JSON proposal containing recommended parameters only; the program adds fixed_input.
        - Infer the required stages from the task and include their stage objects.
        - Use only 参数键名 from candidate_parameters and the parameter knowledge; never output 字段路径.
        - Use meta format 1d_design_input and integer version 1.
        - Use a scalar for one value, a list for explicit values, and a lower/upper/step range only for regular interval sampling.
        - Choose the representation from the sampling need, not merely from evaluator support; keep each range object on one physical JSON line.
        - Keep the expanded combinations from lists and ranges below 10 whenever possible.
        - Do not include fixed values merely to complete the request, and do not return multiple JSON objects.
        """
    ).strip(),
    "surrogate": dedent(
        """
        Maintain the optimization belief for the turbine-design workflow using the evaluated project data.

        Parameter knowledge:
        {parameter_knowledge}

        Evidence and reporting requirements:
        - Use candidate_id and data_file from the data index to associate proposals with evaluator CSV files.
        - Treat validation_failed_fields as the objective fields that failed validation.
        - Record evidence, uncertainty, failed and feasible regions, parameter effects and interactions, and useful next steps.
        - Treat priority 1 as preferred and priority 2 as secondary guidance, not hard locks.
        - Compute feasible counts, failure-field histograms, and pass rates by parameter combination in the workflow's batched analysis when those statistics are needed.
        - After editing, conclude in the belief file's language (Chinese) in at most five sentences: which sections changed, which data supports the changes, and the recommendation for the next round.
        """
    ).strip(),
    "acquisition": dedent(
        """
        Generate the next compact batch of turbine-design parameter proposals from the current belief and proposal history. The evaluator consumes the POST-shaped format and returns CSV results.

        Parameter knowledge:
        {parameter_knowledge}

        Requirements:
        - Return one JSON proposal containing recommended parameters only; the program adds fixed_input.
        - Infer the required stages from the task and include their stage objects.
        - Use only 参数键名 listed in task candidate_parameters; never output 字段路径.
        - Treat candidate priority as guidance rather than a hard lock.
        - Use meta format 1d_design_input and integer version 1.
        - Use a scalar for one value, a list for explicit values, and a lower/upper/step range only for regular interval sampling.
        - Choose the representation from the sampling need and keep expanded combinations below 10 whenever possible.
        - Avoid sufficiently evaluated regions and do not return multiple JSON objects.
        """
    ).strip(),
}


# p1：优先读取 <harness>/prompts/instructions/<name>.md；缺失时回退内置默认值。
THNL_INSTRUCTIONS = {
    name: prompt_text(f"instructions/{name}", text)
    for name, text in _DEFAULT_INSTRUCTIONS.items()
}


_DEFAULT_TASK_PARSER_WORKFLOW = dedent(
        """
        [Context]
        Raw request:
        {input_text}

        Optional related knowledge address:
        {knowledge_address}

        Required output format:
        {output_format}

        [Workflow]
        1. If a related knowledge address is provided, read it only when it resolves inside the authorized workspace.
        2. Interpret the raw request with the Instruction and reference knowledge, then map it to the required task contract.
        3. Do not write or edit files. Return only the completed JSON object.
        """
    ).strip()


THNL_WORKFLOWS = {
    **WORKFLOWS,
    "task_parser": prompt_text("workflows/task_parser", _DEFAULT_TASK_PARSER_WORKFLOW),
}


THNL_CONTEXTS = {
    "task_parser": {
        "parameter_knowledge": PARAMETER_RECOMMENDATION_SKILL_TEXT,
        "output_metric_knowledge": OUTPUT_METRIC_MAPPING_TEXT,
        "output_format": THNL_TASK_OUTPUT_FORMAT,
    },
    "initialization": {
        "parameter_knowledge": PARAMETER_RECOMMENDATION_SKILL_TEXT,
        "output_format": THNL_PARAMETER_OUTPUT_FORMAT,
    },
    "surrogate": {
        "parameter_knowledge": PARAMETER_RECOMMENDATION_SKILL_TEXT,
    },
    "acquisition": {
        "parameter_knowledge": PARAMETER_RECOMMENDATION_SKILL_TEXT,
        "output_format": THNL_PARAMETER_OUTPUT_FORMAT,
    },
}


def render_prompt(name: str, **context: Any) -> str:
    return render(
        THNL_INSTRUCTIONS[name],
        THNL_WORKFLOWS[name],
        THNL_CONTEXTS[name] | context,
    )
