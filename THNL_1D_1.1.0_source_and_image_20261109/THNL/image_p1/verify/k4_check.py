"""p0/p1 通用：K4 检查（可行解不足时是否写 checkpoint）。

p0 预期 ``checkpoint_written=false``（缺陷复现），p1 预期 ``true``（已修复）。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, "/app")

from subsystems.thnl.modules.stop import THNLStopController  # noqa: E402


def main() -> int:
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
        decision = controller.should_stop(
            2, {"artifacts": {"project": str(project), "data_index": str(index)}}
        )
        checkpoint = (json.loads(project.read_text(encoding="utf-8")) or {}).get("checkpoint") or {}
    print(
        json.dumps(
            {
                "should_stop": decision.get("should_stop"),
                "reason": decision.get("reason"),
                "checkpoint": checkpoint,
                "checkpoint_written": bool(checkpoint),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
