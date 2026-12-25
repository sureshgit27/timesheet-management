"""Exercise revision orchestration without performing DDL on a live database."""
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def load_revision():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0002_advanced_reporting.py"
    spec = importlib.util.spec_from_file_location("phase6_revision", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migration(monkeypatch):
    revision = load_revision()
    connection = MagicMock()
    connection.execute.return_value.scalars.return_value = []
    ops = MagicMock()
    monkeypatch.setattr(revision, "_connection", lambda: connection)
    monkeypatch.setattr(revision, "op", ops)
    return revision, connection, ops


def test_phase6_adds_only_new_objects(migration):
    revision, connection, ops = migration
    revision.upgrade()
    assert revision.down_revision == "0001_timesheet_schema"
    assert ops.create_index.call_count == 2
    sql = [c.args[0] for c in connection.exec_driver_sql.call_args_list]
    assert len(sql) == 4
    assert all("SQL SECURITY INVOKER" in s for s in sql)
    assert all("READS SQL DATA" in s for s in sql[1:])
    assert all("DROP " not in s for s in sql)
    assert "LEFT JOIN" in revision.CREATE_SUMMARY
    assert "COUNT(DISTINCT s.id)" in revision.CREATE_SUMMARY
    assert "s.status = 'approved'" in revision.CREATE_VIEW


def test_migration_does_not_overwrite_existing_objects(migration):
    revision, connection, ops = migration
    connection.execute.return_value.scalars.return_value = [revision.VIEW]
    with pytest.raises(RuntimeError, match="already exists"):
        revision.upgrade()
    ops.create_index.assert_not_called()
    connection.exec_driver_sql.assert_not_called()


def test_failed_creation_cleans_only_created_objects(migration):
    revision, connection, ops = migration
    # View and summary created; CSV procedure creation fails.
    connection.exec_driver_sql.side_effect = [None, None, RuntimeError("DDL failure"),
                                              None, None, None, None]
    with pytest.raises(RuntimeError, match="DDL failure"):
        revision.upgrade()
    sql = [c.args[0] for c in connection.exec_driver_sql.call_args_list]
    assert sql[3:] == [
        "DROP PROCEDURE `sp_ts_report_summary`",
        "DROP VIEW `vw_ts_approved_entries`",
        "DROP INDEX `ix_timesheets_approver_week_status` ON `timesheets`",
        "DROP INDEX `ix_timesheets_week_status` ON `timesheets`",
    ]


def test_downgrade_only_targets_phase6_objects(migration):
    revision, connection, ops = migration
    revision.downgrade()
    sql = [c.args[0] for c in connection.exec_driver_sql.call_args_list]
    assert sql == [
        "DROP PROCEDURE `sp_ts_project_hours`", "DROP PROCEDURE `sp_ts_approved_csv`",
        "DROP PROCEDURE `sp_ts_report_summary`", "DROP VIEW `vw_ts_approved_entries`",
    ]
    assert ops.drop_index.call_count == 2
