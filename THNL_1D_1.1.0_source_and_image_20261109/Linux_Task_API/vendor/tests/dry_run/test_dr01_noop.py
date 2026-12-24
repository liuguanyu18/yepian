from tests.dry_run.common import DryRunCase


class DR01NoOpTest(DryRunCase):
    def test_noop_preserves_configuration_behavior_and_external_state(self) -> None:
        version = self.controller.active_version
        before_render = self.host.render()
        before_behavior = self.behavior()
        result = self.controller.submit_patch(self.patch("P0-noop", []))
        self.assertEqual("REJECTED", result.status)
        self.assert_state_restored(before_render, before_behavior, version)
