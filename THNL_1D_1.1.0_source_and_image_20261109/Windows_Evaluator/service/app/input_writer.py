from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_input_json(input_path: Path, parameters: dict[str, Any]) -> None:
    """把已经补全的输入 JSON 写成 EXE 输入文件。

    补默认值的逻辑放在 input_builder.py，这里只负责稳定落盘。
    """

    input_path.parent.mkdir(parents=True, exist_ok=True)

    with input_path.open("w", encoding="utf-8") as file:
        json.dump(parameters, file, ensure_ascii=False, indent=2)
        file.write("\n")
