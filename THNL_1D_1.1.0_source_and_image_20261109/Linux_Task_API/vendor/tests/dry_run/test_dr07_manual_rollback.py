from tests.dry_run.common import DryRunCase


class DR07ManualRollbackTest(DryRunCase):
    def test_historical_versions_can_be_restored_and_reactivated(self) -> None:
        baseline_version = self.controller.active_version
        baseline_render = self.host.render()
        baseline_behavior = self.behavior()
        accepted_version = self.accept_valid()
        accepted_render = self.host.render()
        accepted_behavior = self.behavior()
        history_size = len(self.versions.history())

        self.controller.rollback(baseline_version)
        self.assert_state_restored(baseline_render, baseline_behavior, baseline_version)
        self.controller.rollback(accepted_version)
        self.assert_state_restored(accepted_render, accepted_behavior, accepted_version)
        self.assertEqual(history_size, len(self.versions.history()))
        rollback_events = [event for event in self.audit.events() if event["event_type"] == "manual_rollback"]
        self.assertEqual(2, len(rollback_events))
