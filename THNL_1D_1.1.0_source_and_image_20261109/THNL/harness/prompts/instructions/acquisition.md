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
