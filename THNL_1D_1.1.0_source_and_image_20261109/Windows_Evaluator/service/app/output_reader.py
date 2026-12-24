from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .errors import OutputInvalidError, OutputNotFoundError


def read_output_json(output_path: Path) -> dict[str, Any]:
    """读取 EXE 生成的结果 JSON，并做最基础的结构检查。
    它只确认输出存在、不是空文件、可以解析，并且 JSON 根节点是对象。
    """

    if not output_path.is_file():
        raise OutputNotFoundError(f"Output JSON not found: {output_path}")

    if output_path.stat().st_size == 0:
        raise OutputInvalidError(f"Output JSON is empty: {output_path}")

    try:
        with output_path.open("r", encoding="utf-8-sig") as file:
            result = json.load(file)
    except json.JSONDecodeError as error:
        raise OutputInvalidError(
            f"Output JSON is invalid: {output_path}; {error}"
        ) from error
    except UnicodeError as error:
        raise OutputInvalidError(
            f"Output JSON is not valid UTF-8: {output_path}; {error}"
        ) from error

    if not isinstance(result, dict):
        raise OutputInvalidError(
            f"Output JSON root must be an object: {output_path}"
        )

    return result

