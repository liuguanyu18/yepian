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
