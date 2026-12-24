from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from app.input_contract import input_contract_metadata


class InputContractMetadataTests(unittest.TestCase):
    def test_metadata_is_stable_across_json_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.json"
            second = Path(directory) / "second.json"
            first.write_text(
                '{"meta":{"format":"x","version":1},"value":2}', encoding="utf-8"
            )
            second.write_text(
                '{\n  "value": 2,\n  "meta": {"version": 1, "format": "x"}\n}',
                encoding="utf-8",
            )

            first_meta = input_contract_metadata(first)
            second_meta = input_contract_metadata(second)

            self.assertEqual("x", first_meta["format"])
            self.assertEqual(1, first_meta["version"])
            self.assertEqual(first_meta["sha256"], second_meta["sha256"])


if __name__ == "__main__":
    unittest.main()
