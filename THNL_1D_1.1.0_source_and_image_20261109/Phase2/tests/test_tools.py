from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SERVICE_DIR = Path(__file__).resolve().parents[1] / "service"
sys.path.insert(0, str(SERVICE_DIR))

import app as service  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402


class ToolRegistryTests(unittest.TestCase):
    def test_registry_covers_all_delivered_tools(self) -> None:
        expected = {
            "OneDesign",
            "BladeShape",
            "ChainIO",
            "S2",
            "S1",
            "STAN5",
            "CoolingThermal",
            "PlotResults",
            "MAP",
        }
        self.assertEqual(set(service.TOOLS), expected)

    def test_health_reports_exe_and_assets(self) -> None:
        report = service.health()
        self.assertTrue(all(report["tools"].values()), report["tools"])
        self.assertEqual({k: v for k, v in report["assets"].items() if v}, {})
        self.assertEqual(report["status"], "ok")

    def test_map_tool_directory_is_complete(self) -> None:
        root = service.TOOLS["MAP"]
        self.assertTrue((root / "MAP.exe").is_file())
        # 叶型库是外部依赖，不应在工具目录内
        self.assertFalse((root / "samples").exists())


class MapLibraryValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.library = self.root / "cr15_stator_local_v1_20261109"
        (self.library / "samples").mkdir(parents=True)
        (self.library / "baseline").mkdir()
        (self.library / "library_manifest.json").write_text("{}", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_requires_configured_roots(self) -> None:
        with mock.patch.dict(os.environ, {"PHASE2_MAP_DATA_ROOTS": ""}):
            with self.assertRaises(HTTPException) as ctx:
                service._resolve_map_library(str(self.library))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_accepts_library_inside_whitelist(self) -> None:
        with mock.patch.dict(os.environ, {"PHASE2_MAP_DATA_ROOTS": str(self.root)}):
            self.assertEqual(service._resolve_map_library(str(self.library)), self.library.resolve())

    def test_rejects_library_outside_whitelist(self) -> None:
        other = self.root / "other_root"
        other.mkdir()
        with mock.patch.dict(os.environ, {"PHASE2_MAP_DATA_ROOTS": str(other)}):
            with self.assertRaises(HTTPException):
                service._resolve_map_library(str(self.library))

    def test_rejects_library_without_manifest(self) -> None:
        (self.library / "library_manifest.json").unlink()
        with mock.patch.dict(os.environ, {"PHASE2_MAP_DATA_ROOTS": str(self.root)}):
            with self.assertRaises(HTTPException) as ctx:
                service._resolve_map_library(str(self.library))
        self.assertIn("library_manifest.json", str(ctx.exception.detail))


class MapRequestSchemaTests(unittest.TestCase):
    def test_rejects_invalid_sample_id(self) -> None:
        with self.assertRaises(ValidationError):
            service.MapAnalysisRequest(data_dir="D:/lib", sample_id="bad id!")

    def test_rejects_invalid_steps(self) -> None:
        with self.assertRaises(ValidationError):
            service.MapAnalysisRequest(data_dir="D:/lib", sample_id="CR15S_0042", steps="1000,abc")

    def test_defaults_to_flow_field_run(self) -> None:
        payload = service.MapAnalysisRequest(data_dir="D:/lib", sample_id="CR15S_0042")
        self.assertFalse(payload.mesh_only)
        self.assertEqual(payload.steps, "1000,2000")


if __name__ == "__main__":
    unittest.main()
