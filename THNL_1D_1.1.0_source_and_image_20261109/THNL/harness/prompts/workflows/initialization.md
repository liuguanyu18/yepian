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
