from __future__ import annotations

from textwrap import dedent
from typing import Any

from harness_prompts import prompt_text


_DEFAULT_WORKFLOWS = {
    "initialization": dedent("""
        [Context]
        Task JSON:
        {task_json}

        Required output format:
        {output_format}

        [Workflow]
        1. Read the task and identify the candidate parameters, fixed inputs, and objective.
        2. Build the initial candidate proposal or proposals according to the Instruction.
        3. Use only evaluator fields already present in Task JSON candidate_parameters
           or fixed_input, plus the required meta/stage index/name structure shown in
           the output format. Never add command, commentary, aliases, or invented fields.
        4. Keep numeric values as JSON numbers (or numeric lists/range objects), never
           as strings. A range object contains exactly lower, upper, and step.
        5. stages is an array; every stage must include its one-based integer index.
           compressor_mass_flow_kg_s is a root field, never inside total_parameters.
        6. Return only the required output artifact. Do not call tools.
    """).strip(),
    "surrogate": dedent("""
        [Context]
        Task JSON:
        {task_json}

        Current belief markdown (inline):
        {belief_address}

        Evaluated data and index (inline):
        {data_address}

        Current optimization round: {round_index}

        [Workflow]
        1. Analyze only the inline task, current belief, index, and CSV data above.
        2. Update evidence, feasible/failed regions, parameter effects, uncertainty, and next-round advice.
        3. Return only the Chinese Markdown analysis body. Do not invent or repeat the
           round number, candidate_id, evaluation_id, data filename, or sample counts;
           the program writes those authoritative fields from data/index.json.
        Do not call tools, inspect paths, or emit tool-call syntax. Do not return commentary outside the belief document.
    """).strip(),
    "acquisition": dedent("""
        [Context]
        Task JSON:
        {task_json}

        Current belief:
        {belief}

        Previous candidate history (inline JSON artifacts):
        {history_address}

        Required output format:
        {output_format}

        [Workflow]
        1. Review only the inline task, belief, and candidate history above.
        2. Select the next proposal, avoiding unsupported repetition.
        3. Preserve the evaluator JSON structure from valid history. Use only fields
           present in Task JSON candidate_parameters or fixed_input, plus required
           meta/stage index/name structure; never add command, commentary, aliases,
           or invented fields.
        4. Keep numbers as JSON numbers. Range objects contain exactly lower, upper,
           and step. Every stage includes its one-based integer index, and
           compressor_mass_flow_kg_s stays at the root.
        5. Return one proposal in the required format.
        Do not call tools, inspect paths, or emit tool-call syntax.
    """).strip(),
}


# p1：优先读取 <harness>/prompts/workflows/<name>.md；缺失时回退上面的内置默认值。
WORKFLOWS = {
    name: prompt_text(f"workflows/{name}", text) for name, text in _DEFAULT_WORKFLOWS.items()
}


def render(instruction: str, workflow: str, context: dict[str, Any]) -> str:
    return f"[Instruction]\n{instruction.format(**context).strip()}\n\n{workflow.format(**context).strip()}"


def render_correction_prompt(phase: str, error: str, output_format: str) -> str:
    return (
        f"Your previous {phase} answer could not be used.\n\nError:\n{error}\n\n"
        "Correct the previous answer using the same inline task context. Do not call tools. "
        "Return one corrected answer only.\n\nRequired output format:\n" + output_format
    )
