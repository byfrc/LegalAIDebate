from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from app.config import Settings


class StageSixSecurityTests(unittest.TestCase):
    def test_production_baseline_rejects_mock_open_cors_and_bad_upload_limit(self) -> None:
        base = dict(
            app_timezone="Asia/Shanghai",
            app_environment="production",
            auth_secret_key="a" * 48,
            auth_password="strong-password-for-test",
            model_provider="ollama",
            cors_origins=["https://example.test"],
            max_upload_mb=30,
        )
        Settings.validate_security(SimpleNamespace(**base))
        for change, message in (
            ({"model_provider": "mock"}, "mock"),
            ({"model_provider": "unknown"}, "模型提供方"),
            ({"cors_origins": ["*"]}, "CORS"),
            ({"max_upload_mb": 0}, "MAX_UPLOAD_MB"),
            ({"auth_password": "admin123"}, "AUTH_PASSWORD"),
            ({"auth_secret_key": "gemma4-learning-agent-local-secret-change-me"}, "AUTH_SECRET_KEY"),
        ):
            with self.subTest(change=change):
                with self.assertRaisesRegex(RuntimeError, message):
                    Settings.validate_security(SimpleNamespace(**(base | change)))

    def test_deployment_config_binds_vllm_locally_and_limits_login(self) -> None:
        deploy = Path(__file__).resolve().parents[2] / "deploy"
        vllm = (deploy / "05_start_vllm_with_lora.sh").read_text(encoding="utf-8")
        nginx = (deploy / "nginx.conf").read_text(encoding="utf-8")
        self.assertIn("--host 127.0.0.1", vllm)
        self.assertIn("--served-model-name gemma4-base", vllm)
        self.assertIn("trained_models/gemma4_12b_lora/adapter", vllm)
        self.assertIn("location = /api/auth/login", nginx)
        self.assertIn("location = /api/auth/register", nginx)
        self.assertIn("limit_req zone=login_per_ip", nginx)
        api_start = (deploy / "04_start_dev.sh").read_text(encoding="utf-8")
        self.assertIn("API_HOST:-127.0.0.1", api_start)
        self.assertNotIn("--reload", api_start)
