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
