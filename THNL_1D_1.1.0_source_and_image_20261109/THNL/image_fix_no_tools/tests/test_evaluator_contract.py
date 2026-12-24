from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest

from THNL.image_fix_no_tools.app.subsystems.thnl.evaluator_contract import (
    EvaluatorContractError,
    contract_metadata,
    normalize_evaluator_payload,
    validate_candidate_bounds,
    validate_candidate_definitions,
)


class EvaluatorContractTests(unittest.TestCase):
    def test_embedded_contract_matches_windows_evaluator_template(self) -> None:
        template_path = (
            Path(__file__).resolve().parents[3]
            / "Windows_Evaluator"
            / "service"
            / "default_input.json"
        )
        template = json.loads(template_path.read_text(encoding="utf-8"))
        canonical = json.dumps(
            template, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

        self.assertEqual(hashlib.sha256(canonical).hexdigest(), contract_metadata()["sha256"])

    def test_normalizes_known_model_mistakes(self) -> None:
        result = normalize_evaluator_payload(
            {
                "command": "evaluate",
                "meta": {"format": "1d_design_input", "version": "1"},
                "total_parameters": {
                    "p4_kpa": "1080",
                    "compressor_mass_flow_kg_s": "160",
                },
                "stage_count": "1",
                "stages": [
                    {
                        "design": {
                            "n_rotating_rpm": ["4000", "5000"],
                            "pi_stage": {"lower": "1.6", "upper": "1.8", "step": "0.1"},
                        }
                    }
                ],
            }
        )

        self.assertNotIn("command", result)
        self.assertEqual(160, result["compressor_mass_flow_kg_s"])
        self.assertNotIn("compressor_mass_flow_kg_s", result["total_parameters"])
        self.assertEqual(1, result["stage_count"])
        self.assertEqual(1, result["stages"][0]["index"])
        self.assertEqual([4000, 5000], result["stages"][0]["design"]["n_rotating_rpm"])

    def test_rejects_unknown_engineering_field(self) -> None:
        with self.assertRaisesRegex(EvaluatorContractError, "Unknown evaluator field"):
            normalize_evaluator_payload({"total_parameters": {"invented_flow": 123}})

    def test_rejects_wrong_contract_identity(self) -> None:
        with self.assertRaisesRegex(EvaluatorContractError, "identity mismatch"):
            normalize_evaluator_payload(
                {"meta": {"format": "1d_design_input", "version": 99}}
            )

    def test_rejects_candidate_outside_task_bounds(self) -> None:
        payload = normalize_evaluator_payload(
            {
                "stages": [
                    {"index": 1, "design": {"w_stage": [0.4, 1.2]}}
                ]
            }
        )
        with self.assertRaisesRegex(EvaluatorContractError, "above task upper bound"):
            validate_candidate_bounds(
                payload,
                [
                    {
                        "name": "stages[1].design.w_stage",
                        "bounds": {"lower": 0.0, "upper": 0.95},
                    }
                ],
            )

    def test_rejects_unknown_candidate_definition(self) -> None:
        with self.assertRaisesRegex(EvaluatorContractError, "Unknown candidate parameter"):
            validate_candidate_definitions(
                [
                    {
                        "name": "stages[1].design.not_a_real_parameter",
                        "bounds": {"lower": 0, "upper": 1},
                    }
                ]
            )


if __name__ == "__main__":
    unittest.main()
