from __future__ import annotations

import unittest

from app.contract_health import evaluate_contract_response, require_compatible_evaluator_contract


class EvaluatorContractHealthTests(unittest.TestCase):
    def test_accepts_exact_contract(self) -> None:
        result = evaluate_contract_response(
            {
                "input_contract_format": "1d_design_input",
                "input_contract_version": 1,
                "input_contract_sha256": "abc",
            },
            expected_format="1d_design_input",
            expected_version=1,
            expected_sha256="ABC",
        )
        self.assertTrue(result["compatible"])
        self.assertEqual([], result["mismatched"])

    def test_rejects_mismatched_template_before_task_start(self) -> None:
        result = evaluate_contract_response(
            {
                "input_contract_format": "1d_design_input",
                "input_contract_version": 1,
                "input_contract_sha256": "old",
            },
            expected_format="1d_design_input",
            expected_version=1,
            expected_sha256="new",
        )
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            require_compatible_evaluator_contract(
                {"reachable": True, "contract": result}
            )


if __name__ == "__main__":
    unittest.main()
