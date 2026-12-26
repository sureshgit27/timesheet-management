import ipaddress
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from deployment.init_env import domain_name, make_values, proxy_network, write_env


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / ".gitignore").write_text("/.env.docker\n/.env.docker.production\n/.env.docker.production.mail\n")

    def test_local_configuration(self):
        values = make_values("local", None, None)
        self.assertEqual(values["TS_DOCKER_PUBLIC_ORIGIN"], "http://localhost:8080")
        self.assertEqual(values["TS_DOCKER_RECOVERY_DELIVERY"], "local")
        self.assertEqual(values["TS_DOCKER_NOTIFICATION_DELIVERY"], "local")

    def test_production_configuration(self):
        values = make_values("production", "timesheets.company.com", None)
        self.assertEqual(values["TS_DOCKER_PUBLIC_ORIGIN"], "https://timesheets.company.com")
        self.assertEqual(values["TS_DOCKER_RECOVERY_DELIVERY"], "disabled")
        self.assertEqual(values["TS_DOCKER_NOTIFICATION_DELIVERY"], "disabled")

    def test_unique_high_entropy_credentials(self):
        values = make_values("local", None, None)
        keys = ["TS_DOCKER_ROOT_PASSWORD", "TS_DOCKER_MIGRATE_PASSWORD", "TS_DOCKER_APP_PASSWORD"]
        self.assertEqual(len({values[k] for k in keys}), 3)
        for key in keys:
            self.assertRegex(values[key], r"^[0-9a-f]{64}$")
        self.assertRegex(values["TS_DOCKER_JWT_SECRET"], r"^[0-9a-f]{96}$")
        self.assertNotEqual(values["TS_DOCKER_JWT_SECRET"], make_values("local", None, None)["TS_DOCKER_JWT_SECRET"])

    def test_subnet_isolation(self):
        local = make_values("local", None, None)
        prod = make_values("production", "timesheets.company.com", None)
        self.assertFalse(ipaddress.ip_network(local["TS_DOCKER_PROXY_SUBNET"]).overlaps(
            ipaddress.ip_network(prod["TS_DOCKER_PROXY_SUBNET"])))
        self.assertEqual(proxy_network("10.18.73.0/24"), ("10.18.73.0/24", "10.18.73.250"))

    def test_invalid_subnets(self):
        for value in ["8.8.8.0/24", "10.0.0.0/16", "10.0.0.2/24", "127.0.0.0/24", "::/24"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                proxy_network(value)

    def test_invalid_domain(self):
        for host in ["localhost", "127.0.0.1", "example.local", "https://company.com", "company.com:443",
                     "*.company.com", "company..com", "-test.company.com", "Company.com", "a.com\n"]:
            with self.subTest(host=host), self.assertRaises(ValueError):
                domain_name(host)

    def test_mode_constraints(self):
        with self.assertRaises(ValueError):
            make_values("production", None, None)
        with self.assertRaises(ValueError):
            make_values("local", "timesheets.company.com", None)

    def test_existing_file_preserved(self):
        values = make_values("local", None, None)
        target = write_env(self.root, "local", values)
        prior = target.read_bytes()
        with self.assertRaises(FileExistsError):
            write_env(self.root, "local", make_values("local", None, None))
        self.assertEqual(target.read_bytes(), prior)
        self.assertIn(b"TS_DOCKER_APP_PASSWORD=", prior)
        if os.name != "nt":
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_not_ignored_refused(self):
        (self.root / ".gitignore").write_text("")
        with self.assertRaises(ValueError):
            write_env(self.root, "local", make_values("local", None, None))
        self.assertFalse((self.root / ".env.docker").exists())

    def test_tracked_file_refused(self):
        target = write_env(self.root, "local", make_values("local", None, None))
        subprocess.run(["git", "-C", str(self.root), "add", "-f", target.name], check=True)
        with self.assertRaises(ValueError):
            write_env(self.root, "local", make_values("local", None, None))

    def test_separate_production_env(self):
        local = write_env(self.root, "local", make_values("local", None, None))
        prod = write_env(self.root, "production", make_values("production", "timesheets.company.com", None))
        self.assertNotEqual(local, prod)
        self.assertNotEqual(local.read_bytes(), prod.read_bytes())


if __name__ == "__main__":
    unittest.main()
