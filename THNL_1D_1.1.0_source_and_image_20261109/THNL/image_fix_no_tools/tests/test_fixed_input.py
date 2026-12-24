from __future__ import annotations

import unittest

from THNL.image_fix_no_tools.app.subsystems.thnl.fixed_input import (
    assert_fixed_input_preserved,
    normalize_fixed_input,
)


class NormalizeFixedInputTests(unittest.TestCase):
    def test_discards_invented_compressor_flow(self) -> None:
        fixed_input = {
            "total_parameters": {
                "mass_flow_kg_s": 1080.28,
                "compressor_mass_flow_kg_s": 1080.28,
            }
        }

        result = normalize_fixed_input(fixed_input, "涡轮进口质量流量为 1080.28 kg/s")

        self.assertNotIn("compressor_mass_flow_kg_s", result)
        self.assertNotIn("compressor_mass_flow_kg_s", result["total_parameters"])
        self.assertEqual(result["total_parameters"]["mass_flow_kg_s"], 1080.28)

    def test_moves_explicit_compressor_flow_to_top_level(self) -> None:
        fixed_input = {
            "total_parameters": {"compressor_mass_flow_kg_s": 160},
            "stage_count": 1,
        }

        result = normalize_fixed_input(fixed_input, "压气机进口质量流量为 160 kg/s")

        self.assertEqual(result["compressor_mass_flow_kg_s"], 160)
        self.assertNotIn("compressor_mass_flow_kg_s", result["total_parameters"])

    def test_preserves_explicit_top_level_value(self) -> None:
        fixed_input = {
            "compressor_mass_flow_kg_s": 160,
            "total_parameters": {"compressor_mass_flow_kg_s": 999},
        }

        result = normalize_fixed_input(fixed_input, "compressor mass flow is 160 kg/s")

        self.assertEqual(result["compressor_mass_flow_kg_s"], 160)
        self.assertNotIn("compressor_mass_flow_kg_s", result["total_parameters"])

    def test_does_not_mutate_parser_output(self) -> None:
        fixed_input = {
            "total_parameters": {"compressor_mass_flow_kg_s": 160},
        }

        normalize_fixed_input(fixed_input, "涡轮流量为 1080 kg/s")

        self.assertEqual(fixed_input["total_parameters"]["compressor_mass_flow_kg_s"], 160)

    def test_normalizes_numeric_strings_and_adds_stage_index(self) -> None:
        result = normalize_fixed_input(
            {
                "stage_count": "1",
                "total_parameters": {"p4_kpa": "1080"},
                "stages": [{"design": {"pi_stage": "1.8"}, "cooling": {}}],
            },
            "一级涡轮进口总压1080kPa",
        )

        self.assertEqual(result["stage_count"], 1)
        self.assertEqual(result["total_parameters"]["p4_kpa"], 1080)
        self.assertEqual(result["stages"][0]["index"], 1)
        self.assertEqual(result["stages"][0]["design"]["pi_stage"], 1.8)


class FixedInputPreservationTests(unittest.TestCase):
    def test_accepts_merge_that_only_adds_candidate_fields(self) -> None:
        fixed_input = {
            "stage_count": 1,
            "total_parameters": {"p4_kpa": 1080},
            "stages": [{"index": 1, "design": {"pi_stage": 1.8}}],
        }
        merged = {
            "stage_count": 1,
            "total_parameters": {"p4_kpa": 1080},
            "stages": [
                {
                    "index": 1,
                    "design": {"pi_stage": 1.8, "blade_height_mm": 120},
                    "cooling": {"flow_ratio": 0.12},
                }
            ],
        }

        assert_fixed_input_preserved(fixed_input, merged)

    def test_rejects_overwritten_top_level_value(self) -> None:
        fixed_input = {"total_parameters": {"p4_kpa": 1080}}
        merged = {"total_parameters": {"p4_kpa": 1200}}

        with self.assertRaisesRegex(ValueError, "FIXED_INPUT_MUTATION"):
            assert_fixed_input_preserved(fixed_input, merged)

    def test_rejects_overwritten_stage_value(self) -> None:
        fixed_input = {"stages": [{"index": 1, "design": {"pi_stage": 1.8}}]}
        merged = {"stages": [{"index": 1, "design": {"pi_stage": 2.2}}]}

        with self.assertRaisesRegex(ValueError, "FIXED_INPUT_MUTATION"):
            assert_fixed_input_preserved(fixed_input, merged)

    def test_matches_stages_by_index_not_position(self) -> None:
        fixed_input = {"stages": [{"index": 2, "design": {"pi_stage": 2.0}}]}
        merged = {
            "stages": [
                {"index": 1, "design": {"pi_stage": 1.8}},
                {"index": 2, "design": {"pi_stage": 2.0}},
            ]
        }

        assert_fixed_input_preserved(fixed_input, merged)


if __name__ == "__main__":
    unittest.main()