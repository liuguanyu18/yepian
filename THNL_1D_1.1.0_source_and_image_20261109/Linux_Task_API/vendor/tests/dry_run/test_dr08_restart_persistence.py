from tests.dry_run.common import DryRunCase


class DR08RestartPersistenceTest(DryRunCase):
    def test_accept_reject_and_rollback_state_persist_without_duplicate_application(self) -> None:
        self.accept_valid()
        accepted_version = self.controller.active_version
        accepted_render = self.host.render()
        accepted_behavior = self.behavior()
        history_size = len(self.versions.history())
        ledger_size = len(self.ledger.events())

        self.restart()
        self.assert_state_restored(accepted_render, accepted_behavior, accepted_version)
        self.assertEqual(ledger_size, len(self.ledger.events()))

        rejected = self.controller.submit_patch(self.regression_patch())
        self.assertEqual("REJECTED", rejected.status)
        self.restart()
        self.assert_state_restored(accepted_render, accepted_behavior, accepted_version)
        self.assertEqual(history_size, len(self.versions.history()))

        self.controller.rollback(self.versions.get(accepted_version).parent_id)
        self.restart()
        self.assertEqual(self.versions.get(accepted_version).parent_id, self.controller.active_version)
        self.assertTrue(self.audit.verify())
