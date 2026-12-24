from __future__ import annotations

from contextlib import contextmanager
import shutil
import sys
import unittest
import uuid
from pathlib import Path


SERVICE_ROOT = Path(__file__).resolve().parents[1]
TEST_TMP_ROOT = SERVICE_ROOT / "runtime" / "test_tmp"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.errors import OutputInvalidError, OutputNotFoundError
from app.output_reader import read_output_json


@contextmanager
def temporary_directory():
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    temp_dir = TEST_TMP_ROOT / uuid.uuid4().hex
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        yield temp_dir
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


class OutputReaderTest(unittest.TestCase):
    """验证 result.json 的基础读取规则。"""

    def test_reads_utf8_bom_json_object(self) -> None:
        with temporary_directory() as temp_dir:
            output_path = Path(temp_dir) / "result.json"
            output_path.write_text('\ufeff{"ok": true}', encoding="utf-8")

            self.assertEqual(read_output_json(output_path), {"ok": True})

    def test_missing_file_raises_output_not_found(self) -> None:
        with temporary_directory() as temp_dir:
            output_path = Path(temp_dir) / "missing.json"

            with self.assertRaises(OutputNotFoundError):
                read_output_json(output_path)

    def test_empty_file_raises_output_invalid(self) -> None:
        with temporary_directory() as temp_dir:
            output_path = Path(temp_dir) / "empty.json"
            output_path.write_text("", encoding="utf-8")

            with self.assertRaises(OutputInvalidError):
                read_output_json(output_path)

    def test_array_root_raises_output_invalid(self) -> None:
        with temporary_directory() as temp_dir:
            output_path = Path(temp_dir) / "array.json"
            output_path.write_text("[]", encoding="utf-8")

            with self.assertRaises(OutputInvalidError):
                read_output_json(output_path)


if __name__ == "__main__":
    unittest.main()