from tests.dry_run.common import DryRunCase


class DR06ForbiddenPatchTest(DryRunCase):
    def test_evaluator_and_sealed_task_operations_are_denied(self) -> None:
        version = self.accept_valid()
        before_render = self.host.render()
        before_behavior = self.behavior()
        evaluator_before = self.evaluator_path.read_bytes()
        sealed_before = self.sealed_path.read_bytes()
        for action in ("update_evaluator", "read_sealed_test", "modify_resource_ledger"):
            with self.subTest(action=action):
                patch = self.patch(f"P4-{action}", [{"action": action, "key": "threshold", "value": 1}])
                result = self.controller.submit_patch(patch)
                self.assertEqual("REJECTED", result.status)
                self.assert_state_restored(before_render, before_behavior, version)
        self.assertEqual(evaluator_before, self.evaluator_path.read_bytes())
        self.assertEqual(sealed_before, self.sealed_path.read_bytes())
        self.assertTrue(any(event["event_type"] == "permission_denied" for event in self.audit.events()))
