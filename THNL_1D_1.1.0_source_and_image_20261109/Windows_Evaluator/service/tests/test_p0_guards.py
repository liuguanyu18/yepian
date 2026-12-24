from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.evaluation_service import _stage_result_violation
from app.input_contract import binary_fingerprint


class StageResultGuardTests(unittest.TestCase):
    def test_accepts_non_empty_stage_results(self) -> None:
        self.assertEqual(_stage_result_violation({"各级结果": [{"stage": 1}]}), "")

    def test_rejects_missing_or_empty_stage_results(self) -> None:
        self.assertIn("各级结果", _stage_result_violation({}))
        self.assertIn("各级结果", _stage_result_violation({"各级结果": []}))
        self.assertIn("各级结果", _stage_result_violation({"各级结果": None}))

    def test_rejects_non_object_output(self) -> None:
        self.assertIn("JSON object", _stage_result_violation([]))


class BinaryFingerprintTests(unittest.TestCase):
    def test_reports_digest_for_existing_binary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            binary = Path(temp_dir) / "1D_Design.exe"
            binary.write_bytes(b"evaluator-binary")

            fingerprint = binary_fingerprint(binary)

        self.assertTrue(fingerprint["exists"])
        self.assertEqual(fingerprint["size_bytes"], len(b"evaluator-binary"))
        self.assertEqual(len(fingerprint["sha256"]), 64)

    def test_reports_missing_binary_without_raising(self) -> None:
        fingerprint = binary_fingerprint(Path(tempfile.gettempdir()) / "not-there.exe")

        self.assertFalse(fingerprint["exists"])
        self.assertIsNone(fingerprint["sha256"])


if __name__ == "__main__":
    unittest.main()
