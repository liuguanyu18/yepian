from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


def main() -> None:
    """测试用的假 EXE。

    它的参数形式和真实 EXE 类似：读取 input JSON，写 output JSON。
    通过 input 里的 _test_mode 字段可以模拟各种失败场景。
    """

    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)

    with input_path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    mode = data.get("_test_mode", "success")

    # x2=-999 用于在同一个参数列表里只让某一个执行点失败。
    # 这样可以验证服务会继续运行后续点并生成部分成功的 CSV。
    if data.get("x2") == -999:
        print("fake evaluator stdout diagnostic for x2=-999")
        raise SystemExit(12)

    if mode == "timeout":
        print("fake evaluator entering timeout mode")
        time.sleep(3600)
        return

    if mode == "nonzero":
        print("fake evaluator exits with code 12", file=sys.stderr)
        raise SystemExit(12)

    if mode == "no_output":
        print("fake evaluator exits without output")
        return

    if mode == "invalid_json":
        output_path.write_text("{invalid json", encoding="utf-8")
        return

    result = {
        "score": _sum_numeric_values(data),
        "说明": "结果,正常",
        "各级结果": [
            {
                "级号": stage.get("index"),
                "Ma1": data.get("x2"),
            }
            for stage in data.get("stages", [])
            if isinstance(stage, dict)
        ],
        "received_keys": sorted(data.keys()),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")


def _sum_numeric_values(data: dict[str, Any]) -> float:
    """求和普通数字，避免 bool 被 Python 当作 int 计入。"""

    total = 0.0
    for value in data.values():
        if type(value) in (int, float):
            total += float(value)
    return total


if __name__ == "__main__":
    main()
