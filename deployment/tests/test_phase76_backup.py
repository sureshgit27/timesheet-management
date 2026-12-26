import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta

from deployment.backup import mysql_backup as b

PROJECT = "timesheet-lab"
SCHEMA = {
    "revision": b.SCHEMA_HEAD, "mysql_version": "8.4.0",
    "tables": sorted(b.REQUIRED_TABLES), "views": [b.REQUIRED_VIEW],
    "routines": [["PROCEDURE", x] for x in sorted(b.REQUIRED_ROUTINES)],
    "triggers": [], "events": [],
}
IMAGE = "sha256:" + "a" * 64
CID = "b" * 64
SQL = b"-- MySQL dump\nCREATE TABLE example (id INT);\nINSERT INTO example VALUES (1);\n"


def make_bundle(root, date, suffix):
    name = "backup-" + date.strftime("%Y%m%dT%H%M%SZ") + "-" + suffix
    path = root / name
    path.mkdir()
    archive = path / "database.sql.gz"
    with gzip.open(archive, "wb") as f:
        f.write(SQL)
    manifest = {"format": 1, "project": PROJECT, "database": b.DB, "bundle": name,
                "created_utc": b.utc_text(date), "image": IMAGE, "archive": archive.name,
                "sha256": b.sha256_file(archive), "compressed_bytes": archive.stat().st_size,
                "sql_bytes": len(SQL), "schema": SCHEMA}
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        self.path = make_bundle(self.root, self.now, "01234567")

    def mutate(self, **changes):
        file = self.path / "manifest.json"
        meta = json.loads(file.read_text())
        meta.update(changes)
        file.write_text(json.dumps(meta))

    def test_verify_good(self):
        self.assertEqual(b.verify_bundle(self.path, PROJECT)["sql_bytes"], len(SQL))

    def test_corrupt_archive(self):
        with (self.path / "database.sql.gz").open("ab") as f:
            f.write(b"oops")
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_bad_hash(self):
        self.mutate(sha256="0" * 64)
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_bad_gzip_with_matching_hash(self):
        archive = self.path / "database.sql.gz"
        archive.write_bytes(b"not gzip")
        self.mutate(sha256=b.sha256_file(archive), compressed_bytes=archive.stat().st_size)
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_bad_expanded_size(self):
        self.mutate(sql_bytes=1)
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_project_mismatch(self):
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, "timesheet-production")

    def test_manifest_path_mismatch(self):
        self.mutate(archive="../database.sql.gz")
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_bad_timestamp(self):
        self.mutate(created_utc="2025-01-01T00:00:00Z")
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_wrong_version(self):
        self.mutate(schema=dict(SCHEMA, revision="0004_password_recovery"))
        with self.assertRaises(b.BackupError):
            b.verify_bundle(self.path, PROJECT)

    def test_missing_table(self):
        with self.assertRaises(b.BackupError):
            b.validate_snapshot(dict(SCHEMA, tables=["users"]))

    def test_missing_procedure(self):
        with self.assertRaises(b.BackupError):
            b.validate_snapshot(dict(SCHEMA, routines=[]))

    def test_malicious_identifier(self):
        with self.assertRaises(b.BackupError):
            b.quote_ident("users; DROP TABLE users")

    def test_newest_selection(self):
        old = make_bundle(self.root, self.now - timedelta(days=1), "12345678")
        self.assertEqual(b.choose_bundle(self.root, "latest"), self.path)
        self.assertEqual(b.choose_bundle(self.root, old.name), old)
        with self.assertRaises(b.BackupError):
            b.choose_bundle(self.root, "../outside")

    def test_latest_corruption_not_hidden(self):
        newer = make_bundle(self.root, self.now + timedelta(days=1), "12345678")
        (newer / "manifest.json").unlink()
        self.assertEqual(b.choose_bundle(self.root, "latest"), newer)
        with self.assertRaises(b.BackupError):
            b.verify_bundle(newer, PROJECT)

    def test_retention_dry_run_and_keep(self):
        oldest = make_bundle(self.root, self.now - timedelta(days=40), "12345678")
        recent = make_bundle(self.root, self.now - timedelta(days=2), "23456789")
        with patch.object(b, "utc_now", return_value=self.now):
            self.assertEqual(b.prune(self.root, PROJECT, 30, 2, False), 1)
            self.assertTrue(oldest.exists())
            self.assertEqual(b.prune(self.root, PROJECT, 30, 2, True), 1)
        self.assertFalse(oldest.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(self.path.exists())

    def test_retention_preserves_unverified(self):
        old = make_bundle(self.root, self.now - timedelta(days=40), "12345678")
        (old / "manifest.json").unlink()
        with patch.object(b, "utc_now", return_value=self.now):
            b.prune(self.root, PROJECT, 30, 1, True)
        self.assertTrue(old.exists())

    def test_retention_preserves_extra_files(self):
        old = make_bundle(self.root, self.now - timedelta(days=40), "12345678")
        (old / "private.txt").write_text("unmanaged")
        with patch.object(b, "utc_now", return_value=self.now):
            b.prune(self.root, PROJECT, 30, 1, True)
        self.assertTrue((old / "private.txt").exists())

    def test_operation_lock(self):
        with b.operation_lock(self.root):
            with self.assertRaises(b.BackupError):
                with b.operation_lock(self.root):
                    pass
        self.assertFalse((self.root / ".operation-lock").exists())

    def test_reject_repository_destination(self):
        with self.assertRaises(b.BackupError):
            b.managed_root(b.ROOT / "backups", PROJECT)

    def test_isolated_create_no_live_mounts(self):
        docker = b.Docker("docker", "local")
        with patch.object(b, "command", return_value=CID) as run:
            result = b.create_isolated(docker, IMAGE, "timesheet-restore-test", "token")
        self.assertEqual(result, CID)
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--network")+1], "none")
        self.assertIn("--event-scheduler=OFF", args)
        self.assertNotIn("--mount", args)
        self.assertNotIn("-v", args)
        self.assertNotIn("-p", args)
        self.assertNotIn("--privileged", args)
        for key in ("MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "TS_APP_DB_PASSWORD"):
            secret = run.call_args.kwargs["env"][key]
            self.assertEqual(len(secret), 64)
            self.assertNotIn(secret, args)

    def test_isolation_guard_rejects_wrong_network(self):
        docker = b.Docker("docker", "local")
        with patch.object(b, "command", side_effect=["token", "bridge"]):
            with self.assertRaises(b.BackupError):
                b.verify_isolated(docker, CID, "token")

    def test_isolation_guard_rejects_bind_mount(self):
        docker = b.Docker("docker", "local")
        with patch.object(b, "command", side_effect=["token", "none", '[{"Type":"bind","Destination":"/var/lib/mysql"}]']):
            with self.assertRaises(b.BackupError):
                b.verify_isolated(docker, CID, "token")

    def test_isolation_guard_accepts_volume_only(self):
        docker = b.Docker("docker", "local")
        with patch.object(b, "command", side_effect=["token", "none", '[{"Type":"volume","Destination":"/var/lib/mysql"}]']):
            b.verify_isolated(docker, CID, "token")

    def test_successful_atomic_backup(self):
        docker = b.Docker("docker", "local")
        @contextmanager
        def fake(*a, **k):
            yield io.BytesIO(SQL)
        with patch.object(docker, "source", return_value=(CID, IMAGE)), \
             patch.object(b, "snapshot", return_value=SCHEMA), \
             patch.object(b, "stream_process", fake):
            result = b.backup(docker, self.root, 60)
        self.assertTrue(result.exists())
        self.assertEqual(b.verify_bundle(result, PROJECT)["sql_bytes"], len(SQL))
        self.assertFalse(any(x.name.startswith(".partial-") for x in self.root.iterdir()))

    def test_failed_dump_never_published(self):
        docker = b.Docker("docker", "local")
        @contextmanager
        def fake(*a, **k):
            yield io.BytesIO(SQL)
            raise b.BackupError("transfer failure")
        with patch.object(docker, "source", return_value=(CID, IMAGE)), \
             patch.object(b, "snapshot", return_value=SCHEMA), \
             patch.object(b, "stream_process", fake), self.assertRaises(b.BackupError):
            b.backup(docker, self.root, 60)
        self.assertEqual(b.bundles(self.root), [self.path])

    def test_changed_schema_never_published(self):
        docker = b.Docker("docker", "local")
        @contextmanager
        def fake(*a, **k):
            yield io.BytesIO(SQL)
        with patch.object(docker, "source", return_value=(CID, IMAGE)), \
             patch.object(b, "snapshot", side_effect=[SCHEMA, dict(SCHEMA, views=[])]), \
             patch.object(b, "stream_process", fake), self.assertRaises(b.BackupError):
            b.backup(docker, self.root, 60)
        self.assertEqual(b.bundles(self.root), [self.path])

    def test_real_subprocess_dump_stream(self):
        with b.stream_process([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'abc')"],
                              source=True, timeout=10) as inp:
            self.assertEqual(inp.read(), b"abc")

    def test_real_subprocess_restore_stream(self):
        with b.stream_process([sys.executable, "-c",
                               "import sys; sys.exit(0 if sys.stdin.buffer.read()==b'abc' else 9)"],
                              timeout=10) as out:
            out.write(b"abc")

    def test_real_subprocess_failure(self):
        with self.assertRaises(b.BackupError):
            with b.stream_process([sys.executable, "-c", "raise SystemExit(7)"],
                                  source=True, timeout=10) as inp:
                inp.read()

    def test_restore_drill_uses_own_id_for_cleanup(self):
        docker = b.Docker("docker", "local")
        @contextmanager
        def sink(*a, **k):
            stream = io.BytesIO()
            yield stream
            self.assertEqual(stream.getvalue(), SQL)
        with patch.object(b, "create_isolated", return_value=CID), \
             patch.object(b, "verify_isolated"), \
             patch.object(docker, "query", side_effect=[[["1"]], [["0"]]]), \
             patch.object(b, "stream_process", sink), \
             patch.object(b, "verify_restored", return_value={"users": 3}), \
             patch.object(b, "command", return_value="") as run:
            self.assertEqual(b.restore_drill(docker, self.root, self.path, 60, False), {"users": 3})
        self.assertEqual(run.call_args.args[0], ["docker", "rm", "-f", "-v", CID])

    def test_failed_restore_still_cleans_only_drill(self):
        docker = b.Docker("docker", "local")
        with patch.object(b, "create_isolated", return_value=CID), \
             patch.object(b, "verify_isolated"), \
             patch.object(docker, "query", side_effect=[[["1"]], [["1"]]]), \
             patch.object(b, "command", return_value="") as run, self.assertRaises(b.BackupError):
            b.restore_drill(docker, self.root, self.path, 60, True)
        self.assertEqual(run.call_args.args[0], ["docker", "rm", "-f", "-v", CID])

    def test_successful_keep_does_not_remove(self):
        docker = b.Docker("docker", "local")
        @contextmanager
        def sink(*a, **k):
            yield io.BytesIO()
        with patch.object(b, "create_isolated", return_value=CID), \
             patch.object(b, "verify_isolated"), \
             patch.object(docker, "query", side_effect=[[["1"]], [["0"]]]), \
             patch.object(b, "stream_process", sink), \
             patch.object(b, "verify_restored", return_value={"users": 3}), \
             patch.object(b, "command", return_value="") as run:
            b.restore_drill(docker, self.root, self.path, 60, True)
        run.assert_not_called()

    def test_dump_flags(self):
        for flag in ("--single-transaction", "--quick", "--routines", "--events", "--triggers",
                     "--no-tablespaces", "--set-gtid-purged=OFF", "--hex-blob", "--databases timesheet_db"):
            self.assertIn(flag, b.DUMP)

    def test_production_compose_explicit(self):
        args = b.Docker("docker", "production").compose("ps", "-q", "db")
        self.assertIn("timesheet-production", args)
        self.assertTrue(any(x.endswith("compose.production.yaml") for x in args))
        self.assertTrue(any(x.endswith(".env.docker.production") for x in args))


if __name__ == "__main__":
    unittest.main()
