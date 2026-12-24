from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

SERVICE_DIR = Path(__file__).resolve().parents[1] / "service"
sys.path.insert(0, str(SERVICE_DIR))

from geometry import GeometryInputError, prepare_geometry  # noqa: E402


class GeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        package_root = Path(__file__).resolve().parents[2]
        cls.source_cctx = package_root / "Phase2" / "tools" / "BladeShape" / "examples" / "blade.cctx"
        cls.reference_one = package_root / "Phase2" / "tools" / "OneDesign" / "examples" / "stator.dat"

    def _one_input(self, directory: Path, chord_s: float, alf1: float) -> Path:
        payload = json.loads(self.reference_one.read_text(encoding="utf-8-sig"))
        payload["stages"][0]["design"]["chord_s_mm"] = chord_s
        payload["stages"][0]["design"]["alf1_stage_deg"] = alf1
        path = directory / "one.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def _generate(self, directory: Path, one: Path, source: Path | None = None):
        output = directory / "blade.cctx"
        manifest_path = directory / "geometry_mapping.json"
        manifest = prepare_geometry(
            mode="template",
            one_input_path=one,
            source_cctx_path=source or self.source_cctx,
            output_cctx_path=output,
            manifest_path=manifest_path,
        )
        return output, manifest, json.loads(manifest_path.read_text(encoding="utf-8"))

    def test_reference_design_is_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output, manifest, persisted = self._generate(Path(tmp), self.reference_one)
            self.assertTrue(manifest["reference_identity"])
            self.assertEqual(output.read_bytes(), self.source_cctx.read_bytes())
            self.assertEqual(manifest["output_cctx_sha256"], manifest["input_sha256"]["source_cctx"])
            self.assertEqual(manifest["changed_scalars"], [])
            self.assertEqual(persisted, manifest)
            for blade in manifest["blades"]:
                self.assertEqual(blade["before"], blade["after"])

    def test_chord_scale_and_calibrated_angle_shift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            one = self._one_input(Path(tmp), chord_s=86, alf1=-60)
            output, manifest, _ = self._generate(Path(tmp), one)
            self.assertFalse(manifest["reference_identity"])
            self.assertNotEqual(output.read_bytes(), self.source_cctx.read_bytes())
            self.assertEqual(manifest["mapping"]["chord_scale"], 2)
            self.assertEqual(manifest["mapping"]["nominal_middle_beta2e_deg"], 30)
            for blade in manifest["blades"]:
                before = blade["before"]
                after = blade["after"]
                self.assertAlmostEqual(after["chordLength"], before["chordLength"] * 2)
                self.assertAlmostEqual(after["chordAxial"], before["chordAxial"] * 2)
                self.assertAlmostEqual(after["beta2E"], before["beta2E"] + 15)
            offsets_before = [blade["before"]["beta2E"] for blade in manifest["blades"]]
            offsets_after = [blade["after"]["beta2E"] for blade in manifest["blades"]]
            self.assertAlmostEqual(offsets_after[0] - offsets_after[1], offsets_before[0] - offsets_before[1])
            self.assertAlmostEqual(offsets_after[2] - offsets_after[1], offsets_before[2] - offsets_before[1])
            self.assertIn("radius              = 316.0", output.read_text(encoding="utf-8"))
            self.assertIn("MERCOO", output.read_text(encoding="utf-8"))

    def test_invalid_design_scalars_are_rejected(self) -> None:
        for chord_s, alf1 in [(0, -75), (-43, -75), (43, 0), (43, 90), (43, -90)]:
            with self.subTest(chord_s=chord_s, alf1=alf1), tempfile.TemporaryDirectory() as tmp:
                one = self._one_input(Path(tmp), chord_s=chord_s, alf1=alf1)
                with self.assertRaises(GeometryInputError):
                    self._generate(Path(tmp), one)

    def test_invalid_template_geometry_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "negative.cctx"
            text = self.source_cctx.read_text(encoding="utf-8-sig")
            source.write_text(text.replace("chordLength         = 64.60471944576032", "chordLength         = -64.60471944576032", 1), encoding="utf-8")
            one = self._one_input(Path(tmp), chord_s=86, alf1=-60)
            with self.assertRaisesRegex(GeometryInputError, "mapped chord"):
                self._generate(Path(tmp), one, source)


if __name__ == "__main__":
    unittest.main()
