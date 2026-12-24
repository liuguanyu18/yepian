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
