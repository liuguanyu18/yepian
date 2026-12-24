"""thnl:1.5-p1 验收脚本（在容器内运行）。

输出两类证据：

1. ``renders``：四个阶段的渲染结果哈希与上下文策略，用于“内置默认值 vs 外置文件”
   逐字节比对（两次运行只改 ``THNL_HARNESS_DIR``）；
2. ``k4``：可行解不足时是否写 checkpoint，以及 checkpoint 字段；
3. ``files``：七个关键文件的 sha256，用于与仓库源码逐一核对。

用法：
    python /verify/verify_p1.py
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, "/app")

from harness_prompts import context_policy  # noqa: E402
from subsystems.thnl.prompts import (  # noqa: E402
    THNL_PARAMETER_OUTPUT_FORMAT,
    render_prompt,
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def renders() -> dict[str, object]:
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
    return {
        "harness_dir": os.environ.get("THNL_HARNESS_DIR"),
        "context_policy": context_policy(),
        "contexts": {name: _sha256(render_prompt(name, **kwargs)) for name, kwargs in contexts.items()},
        "lengths": {name: len(render_prompt(name, **kwargs)) for name, kwargs in contexts.items()},
    }


def k4() -> dict[str, object]:
    from subsystems.thnl.modules.stop import THNLStopController

    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = root / "project.json"
        project.write_text(json.dumps({}), encoding="utf-8")
        data_dir = root / "surrogate" / "data"
        data_dir.mkdir(parents=True)
        index = data_dir / "index.json"
        index.write_text(
            json.dumps(
                {
                    "rounds": [
                        {
                            "round_index": 2,
                            "successful_result_count": 3,
                            "feasible_result_count": 0,
                            "feasible_rows": [],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        controller = THNLStopController(
            SimpleNamespace(
                max_feasible_results=10,
                min_observations_before_stop=None,
                max_rounds=5,
                min_feasible_results=1,
            )
        )
        context = {"artifacts": {"project": str(project), "data_index": str(index)}}
        decision = controller.should_stop(2, context)
        checkpoint = (json.loads(project.read_text(encoding="utf-8")) or {}).get("checkpoint") or {}
        return {
            "should_stop": decision.get("should_stop"),
            "reason": decision.get("reason"),
            "checkpoint": checkpoint,
            "checkpoint_written": checkpoint.get("round_index") == 3
            and checkpoint.get("next_phase") == "surrogate",
        }


def files() -> dict[str, str]:
    paths = (
        "prompts.py",
        "subsystems/thnl/prompts.py",
        "subsystems/thnl/modules/acquisition.py",
        "subsystems/thnl/modules/stop.py",
        "harness_prompts.py",
        "agentic_bo.py",
        "integrations/pi/session.py",
    )
    return {
        name: hashlib.sha256((Path("/app") / name).read_bytes()).hexdigest() for name in paths
    }


def main() -> int:
    payload = {"renders": renders(), "k4": k4(), "files": files()}
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
