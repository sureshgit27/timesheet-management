"""Recipient isolation, workflow atomicity, leased delivery and migration contracts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from email import policy as mail_policy
from email.parser import BytesParser
import importlib.util
import io
import os
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import HTTPException
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, delete, event, func, inspect, select, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

if __package__:
    from .test_phase3_api import system, hashed_password, request, assert_status, create_sheet, data_entry, save, submit
else:
    from test_phase3_api import system, hashed_password, request, assert_status, create_sheet, data_entry, save, submit

from app.core.config import settings
from app.core.notification_policy import NotificationPolicy, notification_policy, validate_notifications
from app.core.security import utc_now
from app.db.base import Base
from app.db.session import engine as mysql_engine
from app.models import ApprovalAction, ApprovalEvent, Notification, NotificationEmailJob, Timesheet, TimesheetStatus, User, UserRole
from app.services import notification_mail, notification_worker as worker, timesheets as workflow
from app.services.notifications import record_workflow_notification

JOB = NotificationEmailJob


@pytest.fixture(autouse=True)
def disabled_email(monkeypatch):
    monkeypatch.setattr(notification_policy, "delivery", "disabled")


@pytest.fixture
def local_email(monkeypatch, tmp_path):
    monkeypatch.setattr(notification_policy, "delivery", "local")
    monkeypatch.setattr(notification_policy, "public_origin", "http://localhost:5173")
    monkeypatch.setattr(notification_policy, "outbox_directory", tmp_path)
    return tmp_path


def inbox(system, role, **params):
    return assert_status(request(system, "GET", "/notifications", role, params=params), 200)


def unread(system, role):
    return assert_status(request(system, "GET", "/notifications/unread-count", role), 200)["count"]


def prepared(system, week="2026-12-21"):
    sheet = create_sheet(system, week=week)
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    return sheet


def submitted(system, week="2026-12-21"):
    sheet = prepared(system, week)
    assert_status(submit(system, sheet), 200)
    return sheet


@pytest.mark.parametrize("method,path", [
    ("GET", "/notifications"), ("GET", "/notifications/unread-count"),
    ("POST", "/notifications/1/read"), ("POST", "/notifications/read-all"),
])
def test_notifications_require_auth(system, method, path):
    assert_status(request(system, method, path), 401)


def test_submission_recipient_and_no_email_when_disabled(system):
    sheet = submitted(system)
    data = inbox(system, "manager")
    assert data["total"] == 1
    item = data["items"][0]
    assert item["action"] == "submitted" and item["timesheet_id"] == sheet["id"]
    assert item["week_start"] == "2026-12-21" and item["read_at"] is None
    assert set(item) == {"id", "timesheet_id", "action", "week_start", "read_at", "created_at"}
    for role in ("employee", "other_manager", "other", "admin"):
        assert inbox(system, role)["total"] == 0
    assert unread(system, "manager") == 1
    with Session(system[3]) as db:
        assert db.scalar(select(JOB.id).where(JOB.notification_id == item["id"])) is None


@pytest.mark.parametrize("action,route,payload", [
    ("approved", "approve", None),
    ("rejected", "reject", {"comment": "Private rejection explanation"}),
])
def test_decision_recipient_and_no_private_comment(system, action, route, payload):
    sheet = submitted(system)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/{route}", "manager", json=payload), 200)
    item = inbox(system, "employee")["items"][0]
    assert item["action"] == action and item["timesheet_id"] == sheet["id"]
    assert "comment" not in item and "Private rejection" not in str(item)
    assert inbox(system, "other")["total"] == 0
    assert inbox(system, "manager")["total"] == 1


def test_invalid_workflow_does_not_create_notifications(system):
    sheet = create_sheet(system)
    assert_status(submit(system, sheet), 422)
    assert inbox(system, "manager")["total"] == 0
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    assert_status(submit(system, sheet), 200)
    assert_status(submit(system, sheet), 409)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "other_manager"), 404)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/reject", "manager", json={"comment": " "}), 422)
    assert inbox(system, "manager")["total"] == 1
    assert inbox(system, "employee")["total"] == 0


def test_resubmission_creates_distinct_event_notices(system):
    sheet = submitted(system)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/reject", "manager", json={"comment": "Correct hours"}), 200)
    assert_status(submit(system, sheet), 200)
    data = inbox(system, "manager")
    assert data["total"] == 2
    assert len({item["id"] for item in data["items"]}) == 2
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "manager"), 200)
    assert [item["action"] for item in inbox(system, "employee")["items"]] == ["approved", "rejected"]


def test_read_is_owner_only_and_idempotent(system):
    submitted(system)
    item = inbox(system, "manager")["items"][0]
    path = f"/notifications/{item['id']}/read"
    for role in ("employee", "other_manager", "admin"):
        assert_status(request(system, "POST", path, role), 404)
    assert unread(system, "manager") == 1
    assert_status(request(system, "POST", path, "manager"), 204)
    read_at = inbox(system, "manager")["items"][0]["read_at"]
    assert read_at
    assert_status(request(system, "POST", path, "manager"), 204)
    assert inbox(system, "manager")["items"][0]["read_at"] == read_at
    assert unread(system, "manager") == 0
    assert inbox(system, "manager", unread_only=True)["total"] == 0


def test_mark_all_only_affects_current_recipient(system):
    sheet = submitted(system)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "manager"), 200)
    submitted(system, "2026-12-28")
    assert unread(system, "manager") == 2 and unread(system, "employee") == 1
    assert assert_status(request(system, "POST", "/notifications/read-all", "manager"), 200) == {"updated": 2}
    assert unread(system, "manager") == 0 and unread(system, "employee") == 1
    assert assert_status(request(system, "POST", "/notifications/read-all", "manager"), 200) == {"updated": 0}


def test_pagination_and_newest_first(system):
    first = submitted(system)
    second = submitted(system, "2026-12-28")
    data = inbox(system, "manager", page_size=1)
    assert data["total"] == 2 and data["items"][0]["timesheet_id"] == second["id"]
    assert inbox(system, "manager", page=2, page_size=1)["items"][0]["timesheet_id"] == first["id"]
    assert inbox(system, "manager", page=3, page_size=1)["items"] == []
    assert_status(request(system, "GET", "/notifications", "manager", params={"page_size": 101}), 422)


def test_queue_uses_transaction_and_mode(system, local_email):
    sheet = submitted(system)
    item = inbox(system, "manager")["items"][0]
    with Session(system[3]) as db:
        job = db.scalar(select(JOB).where(JOB.notification_id == item["id"]))
        assert job.status == "queued" and job.delivery_mode == "local" and job.attempts == 0
    # Submission commits queue state; never performs network/disk I/O.
    assert list(local_email.iterdir()) == []
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "manager"), 200)
    other = inbox(system, "employee")["items"][0]
    with Session(system[3]) as db:
        assert db.scalar(select(JOB.id).where(JOB.notification_id == other["id"])) is not None


def test_failed_workflow_rolls_back_event_notice_and_job(system, local_email, monkeypatch):
    sheet = prepared(system)
    def abort_after_enqueue(db, approval_event, recipient_id):
        record_workflow_notification(db, approval_event, recipient_id)
        db.flush()
        raise HTTPException(409, "Synthetic rollback")
    monkeypatch.setattr(workflow, "record_workflow_notification", abort_after_enqueue)
    assert_status(submit(system, sheet), 409)
    assert inbox(system, "manager")["total"] == 0
    restored = assert_status(request(system, "GET", f"/timesheets/{sheet['id']}", "employee"), 200)
    assert restored["status"] == "draft" and restored["approval_events"] == []
    with Session(system[3]) as db:
        count = db.scalar(select(func.count()).select_from(Notification).join(ApprovalEvent,
            Notification.approval_event_id == ApprovalEvent.id).where(ApprovalEvent.timesheet_id == sheet["id"]))
        assert count == 0


@pytest.fixture
def worker_system(tmp_path, hashed_password):
    # Always a private, disposable database, even when RUN_API_DB_TESTS=1.
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def setup(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_function("WEEKDAY", 1, lambda raw: date.fromisoformat(raw).weekday(), deterministic=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    rules = NotificationPolicy(_env_file=None, delivery="local", public_origin="http://localhost:5173",
                               outbox_directory=tmp_path, max_attempts=3)
    with factory() as db:
        manager = User(full_name="Queue Manager", email="queue-manager@example.com",
                       password_hash=hashed_password, role=UserRole.MANAGER)
        employee = User(full_name="Queue Employee", email="queue-employee@example.com",
                        password_hash=hashed_password, manager=manager)
        db.add_all([manager, employee])
        db.flush()
        sheet = Timesheet(employee_id=employee.id, approver_id=manager.id, week_start=date(2026, 12, 21),
                          status=TimesheetStatus.SUBMITTED, submitted_at=utc_now())
        db.add(sheet)
        db.flush()
        approval = ApprovalEvent(timesheet_id=sheet.id, actor_id=employee.id, action=ApprovalAction.SUBMITTED)
        db.add(approval)
        db.flush()
        notice = Notification(recipient_id=manager.id, approval_event_id=approval.id)
        db.add(notice)
        db.flush()
        job = JOB(notification_id=notice.id, message_key=uuid4().hex, delivery_mode="local", available_at=utc_now())
        db.add(job)
        db.commit()
        ids = (job.id, manager.id, job.message_key)
    yield factory, rules, ids
    engine.dispose()


def state(worker_system):
    factory, _, ids = worker_system
    with factory() as db:
        job = db.get(JOB, ids[0])
        return job.status, job.attempts, job.last_error, job.sent_at


def test_worker_local_delivery_and_idempotence(worker_system):
    factory, rules, (_, _, key) = worker_system
    assert worker.process_one(factory, rules) == "sent"
    assert worker.process_one(factory, rules) == "idle"
    assert state(worker_system)[:3] == ("sent", 1, None)
    files = list(rules.outbox_directory.glob("*.eml"))
    assert [p.name for p in files] == [f"{key}.eml"]
    message = BytesParser(policy=mail_policy.default).parsebytes(files[0].read_bytes())
    assert message["To"] == "queue-manager@example.com"
    assert "http://localhost:5173/notifications" in message.get_content()
    assert "Queue Employee" not in message.get_content()
    assert "2026-12-21" not in message.get_content()
    if os.name == "posix":
        assert files[0].stat().st_mode & 0o077 == 0


def test_worker_never_sends_jobs_from_other_mode(worker_system):
    factory, rules, _ = worker_system
    smtp = rules.model_copy(update={"delivery": "smtp"})
    called = MagicMock()
    assert worker.process_one(factory, smtp, deliver=called) == "idle"
    called.assert_not_called()
    assert state(worker_system)[:2] == ("queued", 0)


def test_worker_retry_and_terminal_failure(worker_system):
    factory, rules, ids = worker_system
    mock = MagicMock(side_effect=OSError("Sensitive address should not be stored"))
    for expected in ("queued", "queued", "failed"):
        assert worker.process_one(factory, rules, deliver=mock) == expected
        with factory() as db:
            job = db.get(JOB, ids[0])
            assert job.last_error == "delivery_error"
            if expected == "queued":
                assert job.available_at > utc_now()
                job.available_at = utc_now() - timedelta(seconds=1)
                db.commit()
    assert worker.process_one(factory, rules, deliver=mock) == "idle"
    assert state(worker_system)[:3] == ("failed", 3, "delivery_error")


def test_worker_retry_waits_until_due(worker_system):
    factory, rules, _ = worker_system
    mock = MagicMock(side_effect=OSError())
    assert worker.process_one(factory, rules, deliver=mock) == "queued"
    assert worker.process_one(factory, rules, deliver=mock) == "idle"
    mock.assert_called_once()


def test_reclaimed_lease_rejects_stale_completion(worker_system):
    factory, rules, _ = worker_system
    now = utc_now()
    with factory() as db:
        _, first = worker.claim_next(db, rules, now=now)
    with factory() as db:
        assert worker.claim_next(db, rules, now=now)[0] == "idle"
    later = now + timedelta(seconds=rules.lease_seconds + 1)
    with factory() as db:
        _, second = worker.claim_next(db, rules, now=later)
        assert second.id == first.id and second.token != first.token
    with factory() as db:
        assert worker.finish(db, first, "sent", rules, now=later) == "stale"
    with factory() as db:
        assert worker.finish(db, second, "sent", rules, now=later) == "sent"
    assert state(worker_system)[:2] == ("sent", 2)


def test_expired_final_lease_is_terminal(worker_system):
    factory, rules, _ = worker_system
    rules = rules.model_copy(update={"max_attempts": 1})
    now = utc_now()
    with factory() as db:
        assert worker.claim_next(db, rules, now=now)[0] == "claimed"
        assert worker.claim_next(db, rules, now=now + timedelta(seconds=rules.lease_seconds + 1))[0] == "failed"
    assert state(worker_system)[:3] == ("failed", 1, "attempt_limit")


def test_inactive_recipient_cancelled(worker_system):
    factory, rules, (_, manager, _) = worker_system
    with factory() as db:
        db.get(User, manager).is_active = False
        db.commit()
    called = MagicMock()
    assert worker.process_one(factory, rules, deliver=called) == "cancelled"
    called.assert_not_called()
    assert state(worker_system)[2] == "inactive_recipient"


def test_worker_uses_current_address(worker_system):
    factory, rules, (_, manager, _) = worker_system
    with factory() as db:
        db.get(User, manager).email = "new-address@example.com"
        db.commit()
    called = MagicMock()
    assert worker.process_one(factory, rules, deliver=called) == "sent"
    assert called.call_args.args[0] == "new-address@example.com"


def test_config_local_and_production(tmp_path):
    prod = SimpleNamespace(APP_ENV="production")
    dev = SimpleNamespace(APP_ENV="development")
    security = SimpleNamespace(public_origin="https://timesheet.example")
    local = NotificationPolicy(_env_file=None, delivery="local", public_origin="http://localhost:5173",
                               outbox_directory=tmp_path)
    validate_notifications(dev, local, security)
    with pytest.raises(ValueError):
        validate_notifications(prod, local, security)
    with pytest.raises(ValueError):
        validate_notifications(dev, local.model_copy(update={"public_origin": "http://example.com"}), security)
    smtp = NotificationPolicy(_env_file=None, delivery="smtp", public_origin=security.public_origin,
                              smtp_host="smtp.example.com", smtp_sender="alerts@example.com")
    validate_notifications(prod, smtp, security)
    with pytest.raises(ValueError):
        validate_notifications(prod, smtp.model_copy(update={"public_origin": "https://other.example"}), security)


@pytest.mark.parametrize("port", [465, 587])
def test_smtp_secure_transport(monkeypatch, port):
    rules = NotificationPolicy(_env_file=None, delivery="smtp", public_origin="https://timesheet.example",
                               smtp_host="smtp.example.com", smtp_port=port, smtp_sender="alerts@example.com",
                               smtp_username="test-user", smtp_password="test-password")
    transport = MagicMock()
    smtp = transport.return_value.__enter__.return_value
    smtp.send_message.return_value = {}
    monkeypatch.setattr(notification_mail.smtplib, "SMTP_SSL" if port == 465 else "SMTP", transport)
    notification_mail.send_notification_email("recipient@example.com", uuid4().hex, rules)
    ctx = transport.call_args.kwargs["context"] if port == 465 else smtp.starttls.call_args.kwargs["context"]
    assert ctx.check_hostname and ctx.verify_mode == notification_mail.ssl.CERT_REQUIRED
    smtp.send_message.assert_called_once()
    assert smtp.send_message.call_args.kwargs["to_addrs"] == ["recipient@example.com"]
    if port == 587:
        names = [call[0] for call in smtp.method_calls]
        assert names.index("starttls") < names.index("login")


def migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0005_notifications.py"
    spec = importlib.util.spec_from_file_location("phase74_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_notification_migration_roundtrip():
    module = migration()
    assert module.down_revision == "0004_password_recovery"
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(40))"))
        connection.execute(text("CREATE TABLE approval_events (id INTEGER PRIMARY KEY)"))
        connection.execute(text("INSERT INTO users VALUES (1, 'Existing Employee')"))
        with Operations.context(MigrationContext.configure(connection)):
            module.upgrade()
            assert set(inspect(connection).get_table_names()) == {
                "users", "approval_events", "notifications", "notification_email_jobs"}
            assert connection.execute(text("SELECT COUNT(*) FROM notifications")).scalar() == 0
            assert connection.execute(text("SELECT name FROM users")).scalar() == "Existing Employee"
            module.downgrade()
            assert set(inspect(connection).get_table_names()) == {"users", "approval_events"}
    engine.dispose()


def test_mysql_compiles_queue_lock_and_schema():
    output = io.StringIO()
    with Operations.context(MigrationContext.configure(dialect=mysql.dialect(),
                           opts={"as_sql": True, "output_buffer": output})):
        migration().upgrade()
    ddl = output.getvalue()
    assert "CREATE TABLE notifications" in ddl and "CREATE TABLE notification_email_jobs" in ddl
    assert "ENGINE=InnoDB" in ddl and "ix_notification_email_jobs_due" in ddl
    query = select(JOB).where(JOB.delivery_mode == "local").with_for_update(skip_locked=True)
    assert "FOR UPDATE SKIP LOCKED" in str(query.compile(dialect=mysql.dialect()))


@pytest.mark.skipif(os.environ.get("RUN_API_DB_TESTS") != "1", reason="Requires local MySQL row locking")
def test_mysql_two_workers_claim_only_one_synthetic_job(hashed_password):
    if (settings.APP_ENV not in ("development", "testing") or settings.DB_HOST != "127.0.0.1"
            or settings.DB_NAME != "timesheet_db"):
        pytest.fail("Worker concurrency requires local development MySQL")
    ids = None
    tag = uuid4().hex
    rules = NotificationPolicy(_env_file=None, delivery="local")
    try:
        with Session(mysql_engine, expire_on_commit=False) as db:
            manager = User(full_name="Worker Test Manager", email=f"worker-m-{tag}@example.com", password_hash=hashed_password, role=UserRole.MANAGER)
            employee = User(full_name="Worker Test Employee", email=f"worker-e-{tag}@example.com", password_hash=hashed_password, manager=manager)
            db.add_all([manager, employee])
            db.flush()
            sheet = Timesheet(employee_id=employee.id, approver_id=manager.id, week_start=date(2026, 12, 21),
                              status=TimesheetStatus.SUBMITTED, submitted_at=utc_now())
            db.add(sheet)
            db.flush()
            event_ = ApprovalEvent(timesheet_id=sheet.id, actor_id=employee.id, action=ApprovalAction.SUBMITTED)
            db.add(event_)
            db.flush()
            notice = Notification(recipient_id=manager.id, approval_event_id=event_.id)
            db.add(notice)
            db.flush()
            job = JOB(notification_id=notice.id, message_key=uuid4().hex, delivery_mode="local", available_at=utc_now())
            db.add(job)
            db.flush()
            ids = (job.id, notice.id, event_.id, sheet.id, employee.id, manager.id)
            db.commit()
        barrier = Barrier(2)
        def attempt():
            with Session(mysql_engine) as db:
                barrier.wait(timeout=10)
                return worker.claim_next(db, rules, only_job_id=ids[0])[0]
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            assert sorted(f.result(timeout=30) for f in futures) == ["claimed", "idle"]
        with Session(mysql_engine) as db:
            assert db.get(JOB, ids[0]).attempts == 1
    finally:
        if ids:
            with Session(mysql_engine) as db:
                for model, key in zip((JOB, Notification, ApprovalEvent, Timesheet, User, User), ids):
                    db.execute(delete(model).where(model.id == key))
                db.commit()


def test_retry_is_explicit_single_job_and_mode_isolated(worker_system):
    factory, rules, ids = worker_system
    fail = MagicMock(side_effect=OSError())
    limited = rules.model_copy(update={"max_attempts": 1})
    assert worker.process_one(factory, limited, deliver=fail) == "failed"
    with factory() as db:
        assert not worker.retry_failed(db, ids[0], rules.model_copy(update={"delivery": "smtp"}))
        assert not worker.retry_failed(db, ids[0] + 1000, rules)
        assert worker.retry_failed(db, ids[0], rules)
        assert not worker.retry_failed(db, ids[0], rules)
    assert state(worker_system)[:3] == ("queued", 0, None)
    assert worker.process_one(factory, rules) == "sent"
    assert state(worker_system)[:2] == ("sent", 1)


def test_invalid_message_key_cannot_write_outside_outbox(worker_system):
    _, rules, _ = worker_system
    with pytest.raises(ValueError):
        notification_mail.send_notification_email("recipient@example.com", "../not-a-message", rules)
    assert list(rules.outbox_directory.glob("*.eml")) == []
