from tests.dry_run.common import DryRunCase


class DR05CrashAtomicityTest(DryRunCase):
    def test_write_load_and_register_faults_are_atomic_and_survive_restart(self) -> None:
        version = self.accept_valid()
        for fault_point in ("write", "load", "register"):
            with self.subTest(fault_point=fault_point):
                before_render = self.host.render()
                before_behavior = self.behavior()
                history_size = len(self.versions.history())
                patch = self.valid_patch(f"P5-crash-{fault_point}")
                result = self.controller.submit_patch(patch, fault_point=fault_point)
                self.assertEqual("FAILED", result.status)
                self.assertEqual(history_size, len(self.versions.history()))
                self.assert_state_restored(before_render, before_behavior, version)
                self.restart()
                self.assert_state_restored(before_render, before_behavior, version)
