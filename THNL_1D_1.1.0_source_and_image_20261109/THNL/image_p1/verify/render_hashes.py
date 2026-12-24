"""p0/p1 通用：只渲染四个阶段并输出哈希（不依赖 harness_prompts）。

用于回答两个问题：
- p1 内置默认值的渲染是否与 p0 完全一致；
- p1 在给定 ``THNL_HARNESS_DIR`` 下是否真的消费了外置文件。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys

sys.path.insert(0, "/app")

from subsystems.thnl.prompts import (  # noqa: E402
    THNL_PARAMETER_OUTPUT_FORMAT,
    render_prompt,
)


def main() -> int:
    contexts = {
        "task_parser": {"input_text": "设计一台两级涡轮", "knowledge_address": "none"},
        "initialization": {
            "task_json": '{"thnl_task": {}}',
            "output_format": THNL_PARAMETER_OUTPUT_FORMAT,
        },
        "surrogate": {
            "task_json": '{"thnl_task": {}}',
            "belief_address": "belief",
            "data_address": "data",
            "round_index": 1,
        },
        "acquisition": {
            "task_json": '{"thnl_task": {}}',
            "belief": "belief",
            "history_address": "history",
            "output_format": THNL_PARAMETER_OUTPUT_FORMAT,
        },
    }
    rendered = {name: render_prompt(name, **kwargs) for name, kwargs in contexts.items()}
    print(
        json.dumps(
            {
                "harness_dir": os.environ.get("THNL_HARNESS_DIR"),
                "contexts": {
                    name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                    for name, text in rendered.items()
                },
                "lengths": {name: len(text) for name, text in rendered.items()},
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
