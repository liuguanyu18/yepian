from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import yaml

from app.model_settings import restore_default_model_settings, write_model_settings


class ModelSettingsTests(unittest.TestCase):
    def test_round_trip_preserves_other_config_and_masks_key(self) -> None:
        with TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            config = root / "config.yaml"
            env = root / ".env"
            config.write_text(
                "project_name: thnl\nmodel:\n  provider: openai\n  model: old-model\n  api_key_env: OPENAI_API_KEY\n  base_url_env: OPENAI_BASE_URL\npi:\n  no_tools: true\n",
                encoding="utf-8",
            )
            env.write_text('OTHER_VALUE="keep"\nOPENAI_API_KEY="old-secret"\nOPENAI_BASE_URL="https://old.example/v1"\n', encoding="utf-8")

            result = write_model_settings(
                config,
                env,
                {
                    "model_type": "云端模型",
                    "vendor": "BLSc",
                    "model": "Qwen3.8-Max",
                    "base_url": "https://llmapi.blsc.cn/v1/",
                    "api_key": None,
                    "temperature": 0.7,
                },
            )

            parsed = yaml.safe_load(config.read_text(encoding="utf-8"))
            self.assertEqual("thnl", parsed["project_name"])
            self.assertTrue(parsed["pi"]["no_tools"])
            self.assertEqual("Qwen3.8-Max", parsed["model"]["model"])
            self.assertEqual(0.7, parsed["model"]["temperature"])
            self.assertNotIn("old-secret", str(result))
            self.assertEqual("••••cret", result["api_key_hint"])
            self.assertEqual("https://llmapi.blsc.cn/v1", result["base_url"])
            self.assertIn('OTHER_VALUE="keep"', env.read_text(encoding="utf-8"))

            restored = restore_default_model_settings(config, env)
            self.assertEqual("old-model", restored["model"])
            self.assertEqual("https://old.example/v1", restored["base_url"])
            self.assertEqual("••••cret", restored["api_key_hint"])

    def test_rejects_invalid_url_and_missing_initial_key(self) -> None:
        with TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            config = root / "config.yaml"
            env = root / ".env"
            config.write_text("model:\n  model: test\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Base URL"):
                write_model_settings(config, env, {"model_type": "云端模型", "vendor": "自定义", "model": "test", "base_url": "not-a-url", "api_key": "secret", "temperature": 0.7})
            with self.assertRaisesRegex(ValueError, "API Key"):
                write_model_settings(config, env, {"model_type": "云端模型", "vendor": "自定义", "model": "test", "base_url": "http://localhost:11434/v1", "api_key": None, "temperature": 0.7})


if __name__ == "__main__":
    unittest.main()
