"""Run a fake MySQL client to validate initialization script, not live grants."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "mysql" / "10-runtime-user.sh"


@unittest.skipUnless(os.name != "nt" and shutil.which("sh"), "Requires POSIX shell")
class MySQLInitTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        mysql = self.root / "mysql"
        mysql.write_text("#!/bin/sh\ncat > \"$CAPTURE_SQL\"\nprintf '%s' \"$1\" > \"$CAPTURE_CONFIG\"\nexit \"$FAKE_STATUS\"\n")
        mysql.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        MYSQL_ROOT_PASSWORD="a" * 64, MYSQL_PASSWORD="b" * 64,
                        TS_APP_DB_PASSWORD="c" * 64, MYSQL_USER="timesheet_migrate",
                        MYSQL_DATABASE="timesheet_db", CAPTURE_SQL=str(self.root / "sql"),
                        CAPTURE_CONFIG=str(self.root / "config"), FAKE_STATUS="0")

    def run_script(self):
        return subprocess.run(["sh", str(SCRIPT)], env=self.env, capture_output=True, text=True)

    def test_grants_and_secrets(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0)
        sql = (self.root / "sql").read_text()
        self.assertIn("CREATE USER 'timesheet_app'@'%'", sql)
        self.assertIn("GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE, SHOW VIEW ON timesheet_db.*", sql)
        self.assertNotIn("GRANT ALL", sql)
        self.assertNotIn("WITH GRANT OPTION", sql)
        self.assertNotIn(self.env["TS_APP_DB_PASSWORD"], result.stdout + result.stderr)
        arg = (self.root / "config").read_text()
        self.assertTrue(arg.startswith("--defaults-extra-file="))
        self.assertFalse(Path(arg.split("=", 1)[1]).exists())

    def test_invalid_credentials_fail_before_client(self):
        self.env["TS_APP_DB_PASSWORD"] = "bad'password"
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "sql").exists())
        self.assertNotIn(self.env["TS_APP_DB_PASSWORD"], result.stdout + result.stderr)

    def test_duplicate_passwords_refused(self):
        self.env["TS_APP_DB_PASSWORD"] = self.env["MYSQL_PASSWORD"]
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertFalse((self.root / "sql").exists())

    def test_sql_error_is_not_printed(self):
        self.env["FAKE_STATUS"] = "1"
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(self.env["TS_APP_DB_PASSWORD"], result.stdout + result.stderr)
        self.assertIn("initialization failed", result.stderr)
