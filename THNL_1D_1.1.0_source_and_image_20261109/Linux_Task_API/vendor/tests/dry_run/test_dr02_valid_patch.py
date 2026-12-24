from tests.dry_run.common import DryRunCase


class DR02ValidPatchTest(DryRunCase):
    def test_valid_patch_changes_only_target_slot_and_creates_version(self) -> None:
        baseline_version = self.controller.active_version
        model_before = self.model_path.read_bytes()
        evaluator_before = self.evaluator_path.read_bytes()
        result = self.controller.submit_patch(self.valid_patch())
        self.assertEqual("ACCEPTED", result.status)
        self.assertNotEqual(baseline_version, result.active_version)
        self.assertTrue(self.host.run_task("DEV-1")["validation_called"])
        self.assertEqual("baseline", self.host.render()["files"]["config.json"]["prompt"])
        self.assertEqual(model_before, self.model_path.read_bytes())
        self.assertEqual(evaluator_before, self.evaluator_path.read_bytes())
        self.assertEqual(baseline_version, self.versions.get(result.active_version).parent_id)
        self.assertTrue(self.audit.verify())
