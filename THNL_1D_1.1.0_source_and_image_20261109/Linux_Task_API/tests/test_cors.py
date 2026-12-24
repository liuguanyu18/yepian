from __future__ import annotations

import unittest

from app.main import app


class CorsTests(unittest.TestCase):
    def test_chat_rename_patch_preflight_is_allowed(self) -> None:
        cors = next(
            middleware
            for middleware in app.user_middleware
            if middleware.cls.__name__ == "CORSMiddleware"
        )

        self.assertIn("PATCH", cors.kwargs["allow_methods"])

    def test_model_settings_put_preflight_is_allowed(self) -> None:
        cors = next(
            middleware
            for middleware in app.user_middleware
            if middleware.cls.__name__ == "CORSMiddleware"
        )

        self.assertIn("PUT", cors.kwargs["allow_methods"])


if __name__ == "__main__":
    unittest.main()
