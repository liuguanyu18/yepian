from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app import main
from app.models import Phase2FromPointRequest


class FakeStore:
    def __init__(self, workspace: Path, result: dict):
        self._workspace = workspace
        self.result = result

    def workspace(self, run_id: str) -> Path:
        return self._workspace

    def final_result(self, run_id: str) -> dict:
        return self.result


class Phase2FromPointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        self.default_input = root / "default.json"
        self.default_input.write_text(json.dumps({
            "stage_count": 1,
            "stages": [{"index": 1, "design": {"chord_s_mm": 43, "alf1_stage_deg": -75}}],
        }), encoding="utf-8")
        (self.workspace / "task.json").write_text(json.dumps({"thnl_task": {"fixed_input": {}}}), encoding="utf-8")
        self.rows = [
            {
                "round_index": 0,
                "candidate_id": "cand_a",
                "evaluation_id": "eval_a",
                "result_index": 1,
                "values": {
                    "point_index": "2",
                    "input.stages[1].design.chord_s_mm": "40",
                    "input.stages[1].design.alf1_stage_deg": "20",
                },
            },
            {
                "round_index": 3,
                "candidate_id": "cand_b",
                "evaluation_id": "eval_b",
                "result_index": 6,
                "values": {
                    "point_index": "2",
                    "input.stages[1].design.chord_s_mm": "80",
                    "input.stages[1].design.alf1_stage_deg": "25",
                },
            },
        ]
        self.store = FakeStore(self.workspace, {"feasible_rows": self.rows})
        self.settings = SimpleNamespace(evaluator_default_input=self.default_input)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _payload(self, **changes) -> Phase2FromPointRequest:
        values = {
            "round_index": 3,
            "candidate_id": "cand_b",
            "evaluation_id": "eval_b",
            "result_index": 6,
            "point_index": 2,
        }
        values.update(changes)
        return Phase2FromPointRequest(**values)

    def test_composite_identity_selects_matching_round(self) -> None:
        with patch.object(main, "store", self.store), patch.object(main, "settings", self.settings):
            row, target = main._build_phase2_one_input("run", self._payload())
        self.assertIs(row, self.rows[1])
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["stages"][0]["design"]["chord_s_mm"], 80)
        self.assertEqual(payload["stages"][0]["design"]["alf1_stage_deg"], 25)
        self.assertIn("r3_cand_b_eval_b_result6_point2", target.name)

    def test_repeated_analysis_creates_independent_snapshots(self) -> None:
        with patch.object(main, "store", self.store), patch.object(main, "settings", self.settings):
            _, first = main._build_phase2_one_input("run", self._payload())
            self.rows[1]["values"]["input.stages[1].design.chord_s_mm"] = "99"
            _, second = main._build_phase2_one_input("run", self._payload())
        self.assertNotEqual(first, second)
        self.assertEqual(json.loads(first.read_text(encoding="utf-8"))["stages"][0]["design"]["chord_s_mm"], 80)
        self.assertEqual(json.loads(second.read_text(encoding="utf-8"))["stages"][0]["design"]["chord_s_mm"], 99)

    def test_point_number_alone_does_not_match(self) -> None:
        with patch.object(main, "store", self.store), patch.object(main, "settings", self.settings):
            with self.assertRaises(HTTPException) as caught:
                main._build_phase2_one_input("run", self._payload(candidate_id="wrong"))
        self.assertEqual(caught.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
