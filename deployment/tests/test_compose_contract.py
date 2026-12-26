"""Static configuration checks. Actual Compose and Docker builds are separate."""
import json
from pathlib import Path
import re
import unittest

from deployment.init_env import make_values

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipIf(yaml is None, "Install PyYAML to run static Compose tests")
class ComposeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Loader(yaml.SafeLoader):
            pass
        Loader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
        cls.base = yaml.safe_load((ROOT / "compose.yaml").read_text())
        cls.production = yaml.load((ROOT / "compose.production.yaml").read_text(), Loader=Loader)
        cls.services = cls.base["services"]

    def test_services_and_ports(self):
        self.assertEqual(set(self.services), {"db", "migrate", "api", "worker", "web"})
        self.assertEqual(self.services["web"]["ports"], ["127.0.0.1:8080:80"])
        for name in ("db", "migrate", "api", "worker"):
            self.assertNotIn("ports", self.services[name])

    def test_migrations_gate_runtime(self):
        self.assertEqual(self.services["migrate"]["depends_on"]["db"]["condition"], "service_healthy")
        for name in ("api", "worker"):
            self.assertEqual(self.services[name]["depends_on"]["migrate"]["condition"], "service_completed_successfully")
        self.assertEqual(self.services["web"]["depends_on"]["api"]["condition"], "service_healthy")

    def test_distinct_database_permissions(self):
        self.assertEqual(self.services["migrate"]["environment"]["DB_USER"], "timesheet_migrate")
        for name in ("api", "worker"):
            env = self.services[name]["environment"]
            self.assertEqual(env["DB_USER"], "timesheet_app")
            self.assertEqual(env["DB_PASSWORD"], "${TS_DOCKER_APP_PASSWORD:?}")
            self.assertNotIn("MYSQL_ROOT_PASSWORD", env)

    def test_generated_vars_complete(self):
        for mode, domain in (("local", None), ("production", "timesheets.company.com")):
            values = make_values(mode, domain, None)
            raw = (ROOT / "compose.yaml").read_text() + (ROOT / "compose.production.yaml").read_text()
            names = set(re.findall(r"\$\{(TS_DOCKER_[A-Z_]+):\?", raw))
            self.assertEqual(names, set(values))
            cors = self.services["api"]["environment"]["CORS_ORIGINS"].replace(
                "${TS_DOCKER_PUBLIC_ORIGIN:?}", values["TS_DOCKER_PUBLIC_ORIGIN"])
            self.assertEqual(json.loads(cors), [values["TS_DOCKER_PUBLIC_ORIGIN"]])

    def test_network_restrictions(self):
        self.assertTrue(self.base["networks"]["data"]["internal"])
        self.assertEqual(self.services["db"]["networks"], ["data"])
        self.assertEqual(self.services["web"]["networks"]["proxy"]["ipv4_address"], "${TS_DOCKER_PROXY_IP:?}")
        command = self.services["api"]["command"][-1]
        self.assertIn("--forwarded-allow-ips 127.0.0.1,${TS_DOCKER_PROXY_IP:?}", command)
        self.assertNotIn("--forwarded-allow-ips '*'", command)

    def test_production_and_persistence(self):
        self.assertNotEqual(self.base["name"], self.production["name"])
        self.assertEqual(self.production["services"]["web"]["ports"], ["80:80", "443:443", "443:443/udp"])
        for name in ("api", "worker", "migrate"):
            self.assertEqual(self.production["services"][name]["environment"]["APP_ENV"], "production")
            self.assertTrue(self.services[name]["read_only"])
            self.assertEqual(self.services[name]["cap_drop"], ["ALL"])
        self.assertIn("mysql_data:/var/lib/mysql", self.services["db"]["volumes"])

    def test_build_contexts_prevent_env_copy(self):
        for name in ("backend", "frontend"):
            ignore = (ROOT / name / ".dockerignore").read_text().splitlines()
            self.assertIn(".env", ignore)
            self.assertIn(".env.*", ignore)
        self.assertIn("USER 10001:10001", (ROOT / "backend/Dockerfile").read_text())

    def test_reverse_proxy_and_spa(self):
        routes = (ROOT / "frontend/deployment/Caddyfile.common").read_text()
        self.assertIn("reverse_proxy api:8000", routes)
        self.assertIn("@api path /api/v1 /api/v1/*", routes)
        self.assertIn("try_files {path} /index.html", routes)
        self.assertIn("Content-Security-Policy", routes)
