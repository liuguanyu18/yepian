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
