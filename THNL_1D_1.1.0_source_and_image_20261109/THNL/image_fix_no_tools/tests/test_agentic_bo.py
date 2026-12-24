from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from THNL.image_fix_no_tools.app.agentic_bo import AgenticBO, AgenticBOConfig
from THNL.image_fix_no_tools.app.modules.surrogate import SurrogateConstructionModule


class _Initializer:
    def __init__(self, calls: list[tuple[str, int, bool]]) -> None:
        self.calls = calls

    def initialize(self, context: dict) -> None:
        self.calls.append(("initialize", context["round_index"], False))


class _Surrogate:
    def __init__(self, calls: list[tuple[str, int, bool]]) -> None:
        self.calls = calls

    def update(self, context: dict) -> None:
        self.calls.append(
            ("surrogate", context["round_index"], bool(context.get("final_surrogate_update")))
        )


class _Acquisition:
    def __init__(self, calls: list[tuple[str, int, bool]]) -> None:
        self.calls = calls

    def propose(self, context: dict) -> None:
        self.calls.append(("acquire", context["round_index"], False))


class _Evaluator:
    def __init__(self, calls: list[tuple[str, int, bool]]) -> None:
        self.calls = calls

    def evaluate(self, context: dict) -> None:
        self.calls.append(("evaluate", context["round_index"], False))
        context["observation_count"] = int(context.get("observation_count") or 0) + 1


class _StopController:
    def should_stop(self, round_index: int, context: dict) -> dict:
        return {"should_stop": True, "reason": "test stop", "final_result": {}}


class AgenticBOFinalSurrogateTests(unittest.TestCase):
    def test_refreshes_surrogate_after_the_stopping_evaluation(self) -> None:
        calls: list[tuple[str, int, bool]] = []
        bo = AgenticBO(
            initializer=_Initializer(calls),
            surrogate_builder=_Surrogate(calls),
            acquisition_policy=_Acquisition(calls),
            evaluator=_Evaluator(calls),
            stop_controller=_StopController(),
            config=AgenticBOConfig(max_rounds=1),
        )

        context: dict = {}
        result = bo.run(context)

        self.assertTrue(result["stop_decision"]["should_stop"])
        self.assertEqual(
            calls,
            [
                ("initialize", 0, False),
                ("evaluate", 0, False),
                ("surrogate", 1, False),
                ("acquire", 1, False),
                ("evaluate", 1, False),
                ("surrogate", 1, True),
            ],
        )
        self.assertNotIn("final_surrogate_update", context)

    def test_final_surrogate_keeps_the_checkpoint_stopped(self) -> None:
        class _PiAgent:
            def prompt(self, prompt: str, sub_workspace_dir: str) -> str:
                return "# 优化认知\n\n最终轮评估分析。"

        with tempfile.TemporaryDirectory() as temporary_directory:
            workspace = Path(temporary_directory)
            project_path = workspace / "project.json"
            task_path = workspace / "task.json"
            belief_path = workspace / "agents" / "surrogate" / "belief.md"
            data_dir = workspace / "agents" / "surrogate" / "data"
            index_path = data_dir / "index.json"
            data_dir.mkdir(parents=True)
            project_path.write_text("{}", encoding="utf-8")
            task_path.write_text(json.dumps({"task": "test"}), encoding="utf-8")
            index_path.write_text(
                json.dumps(
                    {
                        "rounds": [
                            {
                                "round_index": 3,
                                "phase": "acquisition",
                                "candidate_id": "cand_final",
                                "evaluation_id": "eval_final",
                                "data_file": "round_003_acquisition_001.csv",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            surrogate = SurrogateConstructionModule(_PiAgent())
            surrogate.render_prompt = lambda *args, **kwargs: "test prompt"

            surrogate.update(
                context={
                    "round_index": 3,
                    "final_surrogate_update": True,
                    "workspace_dir": str(workspace),
                    "artifacts": {
                        "project": project_path,
                        "task": task_path,
                        "belief": belief_path,
                        "data_dir": data_dir,
                    },
                    "task_address": str(task_path),
                    "data_address": str(data_dir),
                    "data_index_address": str(index_path),
                }
            )

            project = json.loads(project_path.read_text(encoding="utf-8"))
            belief = belief_path.read_text(encoding="utf-8")
            self.assertEqual(project["checkpoint"], {"round_index": 3, "next_phase": "stop"})
            self.assertIn('"candidate_id":"cand_final"', belief)
            self.assertIn("最终轮评估分析。", belief)


if __name__ == "__main__":
    unittest.main()
