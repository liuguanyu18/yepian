from tests.dry_run.common import DryRunCase


class DR04RegressionRollbackTest(DryRunCase):
    def test_guard_failure_restores_configuration_behavior_and_history(self) -> None:
        version = self.accept_valid()
        before_render = self.host.render()
        before_behavior = self.behavior()
        history_size = len(self.versions.history())
        result = self.controller.submit_patch(self.regression_patch())
        self.assertEqual("REJECTED", result.status)
        self.assertIsNotNone(result.evaluation)
        self.assertFalse(result.evaluation.guards_passed)
        self.assertEqual(history_size, len(self.versions.history()))
        self.assert_state_restored(before_render, before_behavior, version)
        self.assertTrue(any(event["status"] == "REJECTED" for event in self.ledger.events()))
