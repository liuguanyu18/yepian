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
