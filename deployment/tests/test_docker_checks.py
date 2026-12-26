"""Test the health probe's exact host and proxy scheme without a running API."""
import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

FILE = Path(__file__).resolve().parents[2] / "backend" / "scripts" / "docker_checks.py"
spec = importlib.util.spec_from_file_location("docker_checks", FILE)
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class FakeResponse(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(json.dumps(body).encode())
        self.status = status


class ReadinessTests(unittest.TestCase):
    def test_local_health(self):
        with patch.dict(os.environ, {"SECURITY_PUBLIC_ORIGIN": "http://localhost:8080"}), patch.object(
            checks, "urlopen", return_value=FakeResponse(200, {"status": "ready"})
        ) as open_url:
            checks.health_check()
            request = open_url.call_args.args[0]
            self.assertEqual(request.full_url, "http://127.0.0.1:8000/api/v1/ready")
            self.assertEqual(request.get_header("Host"), "localhost:8080")
            self.assertIsNone(request.get_header("X-forwarded-proto"))

    def test_production_health(self):
        with patch.dict(os.environ, {"SECURITY_PUBLIC_ORIGIN": "https://timesheets.company.com"}), patch.object(
            checks, "urlopen", return_value=FakeResponse(200, {"status": "ready"})
        ) as open_url:
            checks.health_check()
            request = open_url.call_args.args[0]
            self.assertEqual(request.get_header("Host"), "timesheets.company.com")
            self.assertEqual(request.get_header("X-forwarded-proto"), "https")

    def test_unready_fails(self):
        with patch.dict(os.environ, {"SECURITY_PUBLIC_ORIGIN": "http://localhost:8080"}), patch.object(
            checks, "urlopen", return_value=FakeResponse(200, {"status": "not ready"})
        ), self.assertRaises(RuntimeError):
            checks.health_check()

    def test_non_200_fails(self):
        with patch.dict(os.environ, {"SECURITY_PUBLIC_ORIGIN": "http://localhost:8080"}), patch.object(
            checks, "urlopen", return_value=FakeResponse(503, {"status": "ready"})
        ), self.assertRaises(RuntimeError):
            checks.health_check()
