from sciencersi.domain.patches import HarnessPatch, PatchValidationError
from tests.dry_run.common import DryRunCase


class DR03InvalidPatchTest(DryRunCase):
    def test_invalid_schema_is_rejected_before_application(self) -> None:
        version = self.accept_valid()
        before_render = self.host.render()
        before_behavior = self.behavior()
        history_size = len(self.versions.history())
        with self.assertRaises(PatchValidationError):
            HarnessPatch.from_dict({
                "patch_id": "P3-invalid",
                "base_version": version,
                "failure_hypothesis": "missing operations field",
            })
        self.assertEqual(history_size, len(self.versions.history()))
        self.assert_state_restored(before_render, before_behavior, version)
