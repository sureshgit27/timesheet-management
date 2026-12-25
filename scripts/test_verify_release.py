"""Self-tests for verifier helpers and aggregate integrity SQL. No MySQL or network."""
from contextlib import redirect_stdout
from datetime import date
import io
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from verify_release import (
    CheckError, Evidence, INTEGRITY_QUERIES, allowed_origin, check_local_target,
    is_sensitive_project_path, passed_count, weak_secret,
)


class HelperTests(unittest.TestCase):
    def test_public_environment_files_allowed(self):
        self.assertFalse(is_sensitive_project_path("backend/.env.example"))
        self.assertFalse(is_sensitive_project_path("frontend/.env.production.template"))
        self.assertFalse(is_sensitive_project_path("backend/alembic/versions/schema.py"))

    def test_secrets_and_generated_files_detected(self):
        for path in (
            "backend/.env", "frontend/.env.local", "backend/.env.prod",
            "certs/key.pem", "backend/.venv/Scripts/python.exe",
            "frontend/node_modules/x/file.js", "frontend/dist/index.html",
            "data/timesheet.sqlite", "backup/dump.sql.gz",
        ):
            with self.subTest(path=path):
                self.assertTrue(is_sensitive_project_path(path))

    def test_counts(self):
        self.assertEqual(passed_count("\x1b[32m109 passed\x1b[0m, 1 warning"), 109)
        self.assertEqual(passed_count("  Test Files  6 passed (6)\n      Tests  95 passed (95)", vitest=True), 95)
        self.assertEqual(passed_count("65 failed"), 0)

    def test_origin(self):
        self.assertTrue(allowed_origin("http://localhost:5173"))
        self.assertTrue(allowed_origin("https://timesheet.example.com"))
        for origin in ("*", "https://*.example.com", "https://example.com/path",
                       "https://a:b@example.com", "https://example.com?x=1"):
            with self.subTest(origin=origin):
                self.assertFalse(allowed_origin(origin))

    def test_placeholders(self):
        self.assertTrue(weak_secret("your-secret-key-with-extra-characters"))
        self.assertTrue(weak_secret("a" * 64))
        self.assertFalse(weak_secret("bade53cc9306f12a93786df4942fdeb67a12cbf"))

    def test_evidence_redacts_unexpected_exception_message(self):
        evidence = Evidence()
        def fail():
            raise RuntimeError("secret-should-not-be-recorded")
        with redirect_stdout(io.StringIO()):
            self.assertFalse(evidence.run("safe probe", fail))
        self.assertNotIn("secret-should-not-be-recorded", evidence.results[-1].detail)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            with redirect_stdout(io.StringIO()):
                evidence.write(path, False, False, None)
            self.assertEqual(json.loads(path.read_text())["result"], "FAIL")
            with self.assertRaises(FileExistsError):
                evidence.write(path, False, False, None)

    def test_local_guard_rejects_production_or_remote_database(self):
        class URL:
            def get_backend_name(self): return "mysql"
            host = "127.0.0.1"
            database = "timesheet_db"
        engine = SimpleNamespace(url=URL())
        settings = SimpleNamespace(APP_ENV="development", DB_HOST="127.0.0.1", DB_NAME="timesheet_db")
        self.assertIn("local-development", check_local_target(settings, engine))
        settings.APP_ENV = "production"
        with self.assertRaises(CheckError):
            check_local_target(settings, engine)
        settings.APP_ENV = "testing"
        engine.url.host = "mysql.example.com"
        with self.assertRaises(CheckError):
            check_local_target(settings, engine)


class IntegritySQLTests(unittest.TestCase):
    """A deliberately unconstrained miniature Phase 2 schema checks detection paths."""
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.create_function("WEEKDAY", 1, lambda value: date.fromisoformat(value).weekday())
        self.db.executescript("""
            CREATE TABLE users (id INTEGER, role TEXT);
            CREATE TABLE projects (id INTEGER, manager_id INTEGER);
            CREATE TABLE tasks (id INTEGER, project_id INTEGER);
            CREATE TABLE project_assignments (project_id INTEGER, employee_id INTEGER);
            CREATE TABLE timesheets (
                id INTEGER, employee_id INTEGER, approver_id INTEGER, week_start TEXT,
                status TEXT, submitted_at TEXT, reviewed_at TEXT
            );
            CREATE TABLE timesheet_entries (
                id INTEGER, timesheet_id INTEGER, employee_id INTEGER, project_id INTEGER,
                task_id INTEGER, day_index INTEGER, hours NUMERIC, is_billable INTEGER,
                hourly_rate NUMERIC
            );
            CREATE TABLE approval_events (
                id INTEGER, timesheet_id INTEGER, actor_id INTEGER, action TEXT, comment TEXT
            );
            CREATE TABLE refresh_tokens (token_hash TEXT);
            INSERT INTO users VALUES (1,'employee'),(2,'manager'),(3,'employee');
            INSERT INTO projects VALUES (1,2);
            INSERT INTO tasks VALUES (1,1),(2,1);
            INSERT INTO project_assignments VALUES (1,1),(1,3);
            INSERT INTO timesheets VALUES
                (1,1,2,'2026-12-21','approved','2026-12-25T08:00','2026-12-25T09:00'),
                (2,3,NULL,'2026-12-21','draft',NULL,NULL);
            INSERT INTO timesheet_entries VALUES
                (1,1,1,1,1,0,7.5,1,1000),
                (2,1,1,1,2,0,1.5,0,0);
            INSERT INTO approval_events VALUES
                (1,1,1,'submitted',NULL),(2,1,2,'approved',NULL);
        """)
        self.db.execute("INSERT INTO refresh_tokens VALUES (?)", ("a" * 64,))

    def tearDown(self):
        self.db.close()

    def count(self, name):
        return self.db.execute(INTEGRITY_QUERIES[name]).fetchone()[0]

    def test_valid_records_pass_all_queries(self):
        for name in INTEGRITY_QUERIES:
            with self.subTest(name=name):
                self.assertEqual(self.count(name), 0)

    def test_daily_total_detection(self):
        self.db.execute("UPDATE timesheet_entries SET hours=13")
        self.assertEqual(self.count("daily totals exceeding 24 hours"), 1)

    def test_duplicate_week_detection(self):
        self.db.execute("INSERT INTO timesheets VALUES (3,1,NULL,'2026-12-21','draft',NULL,NULL)")
        self.assertEqual(self.count("duplicate employee-week sheets"), 1)

    def test_relation_mismatch_detection(self):
        self.db.execute("UPDATE timesheet_entries SET employee_id=3 WHERE id=1")
        self.assertEqual(self.count("mismatched entry ownership, task, or assignment"), 1)

    def test_approved_sheet_requires_entries(self):
        self.db.execute("DELETE FROM timesheet_entries")
        self.assertEqual(self.count("reviewable or approved timesheets without entries"), 1)

    def test_review_history_mismatch_detection(self):
        self.db.execute("UPDATE approval_events SET action='rejected', comment='Fix' WHERE id=2")
        self.assertEqual(self.count("review history inconsistent with current status"), 1)

    def test_rejected_sheet_can_be_edited_to_empty(self):
        self.db.execute("UPDATE timesheets SET status='rejected' WHERE id=1")
        self.db.execute("UPDATE approval_events SET action='rejected',comment='Fix' WHERE id=2")
        self.db.execute("DELETE FROM timesheet_entries")
        self.assertEqual(self.count("reviewable or approved timesheets without entries"), 0)
        self.assertEqual(self.count("review history inconsistent with current status"), 0)

    def test_missing_rejection_comment(self):
        self.db.execute("UPDATE approval_events SET action='rejected',comment=' ' WHERE id=2")
        self.assertEqual(self.count("rejection events missing comments"), 1)


if __name__ == "__main__":
    unittest.main()
