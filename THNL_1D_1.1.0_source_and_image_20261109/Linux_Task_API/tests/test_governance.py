from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.governance import (
    FileTransaction,
    GovernanceError,
    GovernancePolicy,
    ReadOnlyViolation,
    VersionLedger,
    build_release_fingerprint,
    decide_candidate,
    default_read_only_targets,
    record_task_release,
)


class ReadOnlyPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.evaluator = self.root / "evaluator"
        self.ledger_dir = self.root / "_governance"
        self.policy = GovernancePolicy(
            default_read_only_targets(
                evaluator_root=self.evaluator,
                resource_ledger=self.ledger_dir,
            )
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_rejects_writes_inside_protected_directory(self) -> None:
        with self.assertRaises(ReadOnlyViolation):
            self.policy.assert_writable(self.evaluator / "1D_Design.exe")

    def test_allows_writes_outside_protected_paths(self) -> None:
        self.policy.assert_writable(self.root / "workspace" / "candidate.json")

    def test_missing_optional_target_is_not_declared(self) -> None:
        targets = default_read_only_targets(resource_ledger=self.ledger_dir)
        self.assertEqual([item.target_id for item in targets], ["resource_ledger"])


class ReleaseFingerprintTests(unittest.TestCase):
    def test_fingerprint_is_stable_and_sensitive_to_facets(self) -> None:
        contract = {"format": "thnl-input", "version": 1, "sha256": "a" * 64}
        first = build_release_fingerprint(image="thnl:1.5", input_contract=contract)
        second = build_release_fingerprint(image="thnl:1.5", input_contract=contract)
        changed = build_release_fingerprint(image="thnl:1.6", input_contract=contract)

        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertNotEqual(first["fingerprint"], changed["fingerprint"])

    def test_rejects_incomplete_input_contract(self) -> None:
        with self.assertRaises(GovernanceError):
            build_release_fingerprint(
                image="thnl:1.5",
                input_contract={"format": "thnl-input", "version": 1},
            )


class CandidateDecisionTests(unittest.TestCase):
    def test_accepts_only_strict_improvement_without_regression(self) -> None:
        decision = decide_candidate(
            {"efficiency": 0.90, "pressure_ratio": 4.0},
            {"efficiency": 0.91, "pressure_ratio": 4.0},
            guards={"fixed_input_preserved": True, "contract_valid": True},
            maximize={"efficiency"},
        )
        self.assertTrue(decision["accepted"])
        self.assertEqual(decision["improvements"], ["efficiency"])

    def test_rejects_regression_or_failed_guard(self) -> None:
        regression = decide_candidate(
            {"efficiency": 0.90, "pressure_ratio": 4.0},
            {"efficiency": 0.89, "pressure_ratio": 4.1},
            guards={"fixed_input_preserved": True},
            maximize={"efficiency", "pressure_ratio"},
        )
        failed_guard = decide_candidate(
            {"efficiency": 0.90},
            {"efficiency": 0.95},
            guards={"fixed_input_preserved": False},
            maximize={"efficiency"},
        )

        self.assertFalse(regression["accepted"])
        self.assertEqual(regression["regressions"], ["efficiency"])
        self.assertFalse(failed_guard["accepted"])
        self.assertEqual(failed_guard["failed_guards"], ["fixed_input_preserved"])

    def test_rejects_candidate_that_does_not_improve(self) -> None:
        decision = decide_candidate(
            {"efficiency": 0.90},
            {"efficiency": 0.90},
            guards={"ok": True},
            maximize={"efficiency"},
        )
        self.assertFalse(decision["accepted"])


class VersionLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.path = Path(self._temp.name) / "versions.jsonl"
        self.ledger = VersionLedger(self.path)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_append_builds_a_verifiable_chain(self) -> None:
        self.ledger.append("candidate", {"id": "v1"})
        self.ledger.append("candidate", {"id": "v2"})

        result = self.ledger.verify()

        self.assertTrue(result["valid"])
        self.assertEqual(result["entry_count"], 2)
        self.assertTrue(result["last_hash"])

    def test_tampering_is_detected(self) -> None:
        self.ledger.append("candidate", {"id": "v1"})
        records = [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        records[0]["payload"]["id"] = "tampered"
        self.path.write_text(
            json.dumps(records[0], ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        result = self.ledger.verify()

        self.assertFalse(result["valid"])
        self.assertEqual(result["problems"][0]["reason"], "hash_mismatch")


class FileTransactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.protected = self.root / "evaluator"
        self.policy = GovernancePolicy(
            default_read_only_targets(evaluator_root=self.protected)
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_rollback_restores_previous_content(self) -> None:
        target = self.root / "adapter" / "rules.md"
        target.parent.mkdir(parents=True)
        target.write_text("baseline", encoding="utf-8")

        transaction = FileTransaction(self.root, self.policy)
        transaction.apply({"adapter/rules.md": "candidate"})
        self.assertEqual(target.read_text(encoding="utf-8"), "candidate")

        transaction.rollback()
        self.assertEqual(target.read_text(encoding="utf-8"), "baseline")

    def test_rejects_protected_target(self) -> None:
        transaction = FileTransaction(self.root, self.policy)
        with self.assertRaises(ReadOnlyViolation):
            transaction.apply({"evaluator/config.json": "{}"})

    def test_rejects_path_escape(self) -> None:
        transaction = FileTransaction(self.root, self.policy)
        with self.assertRaises(GovernanceError):
            transaction.apply({"../outside.txt": "x"})


class TaskReleaseBindingTests(unittest.TestCase):
    def test_release_json_and_ledger_entry_are_written(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            ledger = VersionLedger(root / "_governance" / "versions.jsonl")
            fingerprint = build_release_fingerprint(
                image="thnl:1.5",
                input_contract={"format": "thnl-input", "version": 1, "sha256": "b" * 64},
            )
            workspace = root / "task_001" / "workspace"

            payload = record_task_release(workspace, fingerprint, ledger)

            self.assertEqual(payload["fingerprint"], fingerprint["fingerprint"])
            written = json.loads((workspace / "release.json").read_text(encoding="utf-8"))
            self.assertEqual(written["fingerprint"], fingerprint["fingerprint"])
            self.assertEqual(ledger.entries()[0]["kind"], "task_release")
            self.assertTrue(ledger.verify()["valid"])


if __name__ == "__main__":
    unittest.main()
