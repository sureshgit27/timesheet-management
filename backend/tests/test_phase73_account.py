"""Account workflow tests. RUN_API_DB_TESTS=1 reuses isolated MySQL fixtures."""
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from email import policy as email_policy
from email.parser import BytesParser
import importlib.util
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from alembic.migration import MigrationContext
import io
from sqlalchemy.dialects import mysql
from alembic.operations import Operations
import jwt
from jwt.exceptions import InvalidTokenError as JWTError
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, delete, inspect, select, text
from sqlalchemy.orm import Session

if __package__:
    from .test_phase3_api import system, hashed_password, PASSWORD, API, assert_status, login, request
else:
    from test_phase3_api import system, hashed_password, PASSWORD, API, assert_status, login, request

from app.api.v1.endpoints import auth as endpoint
from app.core.config import settings
from app.core.recovery_policy import RecoveryPolicy, recovery, validate_recovery
from app.core.security import create_token, decode_token, token_digest, utc_now
from app.models import AuditLog, PasswordResetToken, RefreshToken, User
from app.services import recovery_mail, account
from app.db.session import engine as mysql_engine
from scripts.purge_expired_reset_tokens import purge_expired

NEW = "New-Testing-Password-2026"


@pytest.fixture
def delivery(monkeypatch, tmp_path):
    monkeypatch.setattr(recovery, "delivery", "local")
    monkeypatch.setattr(recovery, "public_origin", "http://localhost:5173")
    monkeypatch.setattr(recovery, "outbox_directory", tmp_path)
    monkeypatch.setattr(recovery, "expires_minutes", 15)
    monkeypatch.setattr(recovery, "forgot_account_limit", 3)
    monkeypatch.setattr(recovery, "forgot_ip_limit", 20)
    monkeypatch.setattr(recovery, "change_account_limit", 8)
    sent, changed = [], []
    monkeypatch.setattr(endpoint, "send_reset_email", lambda email, token: sent.append((email, token)))
    monkeypatch.setattr(endpoint, "send_password_changed", lambda email: changed.append(email))
    return sent, changed


def forgot(system, email=None):
    return request(system, "POST", "/auth/forgot-password",
                   json={"email": email or system[1]["employee_email"]})


def reset(system, token, password=NEW):
    return request(system, "POST", "/auth/reset-password", json={"token": token, "new_password": password})


def token_for(system, delivery):
    assert_status(forgot(system), 202)
    return delivery[0][-1][1]


def test_recovery_disabled(system, monkeypatch):
    monkeypatch.setattr(recovery, "delivery", "disabled")
    assert assert_status(request(system, "GET", "/auth/recovery-policy"), 200) == {"recovery_enabled": False}
    assert_status(forgot(system), 503)
    assert_status(reset(system, secrets.token_urlsafe(32)), 503)


def test_generic_response_and_storage(system, delivery):
    known = forgot(system)
    unknown = forgot(system, f"missing-{system[1]['tag']}@example.com")
    assert assert_status(known, 202) == assert_status(unknown, 202)
    assert len(delivery[0]) == 1
    email, raw = delivery[0][0]
    assert email == system[1]["employee_email"] and raw not in known.text
    with Session(system[3]) as db:
        record = db.scalar(select(PasswordResetToken).where(PasswordResetToken.user_id == system[1]["employee"]))
        assert record.token_hash == token_digest(raw) and record.token_hash != raw
        assert record.consumed_at is None and record.issued_version == 0
        assert timedelta(minutes=14) < record.expires_at - utc_now() <= timedelta(minutes=15)


def test_inactive_account_same_response(system, delivery):
    assert_status(request(system, "DELETE", f"/users/{system[1]['employee']}", "admin"), 200)
    assert assert_status(forgot(system), 202) == assert_status(forgot(system, f"unknown-{system[1]['tag']}@example.com"), 202)
    assert delivery[0] == []


def test_reset_revokes_sessions_and_all_links(system, delivery):
    data, response = login(system)
    client, ids, _, bind = system
    old_cookie = response.cookies.get(endpoint.REFRESH_NAME)
    old_headers = {"Authorization": f"Bearer {data['access_token']}"}
    first = token_for(system, delivery)
    second = token_for(system, delivery)
    assert first != second
    result = reset(system, first)
    assert_status(result, 204)
    assert any("Max-Age=0" in item for item in result.headers.get_list("set-cookie"))
    assert delivery[1] == [ids["employee_email"]]
    assert_status(client.get(f"{API}/auth/me", headers=old_headers), 401)
    # Explicit stale cookie rather than relying on the client's cookie deletion.
    assert_status(client.post(f"{API}/auth/refresh", headers={
        "Cookie": f"{endpoint.REFRESH_NAME}={old_cookie}; {endpoint.CSRF_NAME}={data['csrf_token']}",
        "X-CSRF-Token": data["csrf_token"],
    }), 401)
    assert_status(reset(system, first), 400)
    assert_status(reset(system, second), 400)
    assert_status(client.post(f"{API}/auth/login", json={"email": ids["employee_email"], "password": PASSWORD}), 401)
    new_data = assert_status(client.post(f"{API}/auth/login", json={"email": ids["employee_email"], "password": NEW}), 200)
    assert decode_token(new_data["access_token"], "access")["ver"] == 1
    assert_status(client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {new_data['access_token']}"}), 200)
    with Session(bind) as db:
        assert db.get(User, ids["employee"]).auth_version == 1
        assert all(row.consumed_at is not None for row in db.scalars(
            select(PasswordResetToken).where(PasswordResetToken.user_id == ids["employee"])))
        old = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(old_cookie)))
        assert old.revoked_at is not None
        assert db.scalar(select(AuditLog).where(AuditLog.entity_id == ids["employee"], AuditLog.action == "auth.password_reset"))


def test_expired_reset_link(system, delivery):
    raw = token_for(system, delivery)
    with Session(system[3], join_transaction_mode="create_savepoint") as db:
        record = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_digest(raw)))
        record.expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    assert_status(reset(system, raw), 400)
    login(system)


def test_invalid_reset_and_validation_redact(system, delivery):
    raw = secrets.token_urlsafe(32)
    assert_status(reset(system, raw), 400)
    r = reset(system, "sensitive-invalid-token", "secret-short")
    assert_status(r, 422)
    assert "sensitive-invalid-token" not in r.text and "secret-short" not in r.text


def test_password_policy_does_not_consume_valid_token(system, delivery):
    raw = token_for(system, delivery)
    assert_status(reset(system, raw, "é" * 37), 422)
    assert_status(reset(system, raw), 204)


def test_forgot_account_throttle_nonexistent(system, delivery):
    email = f"absent-{system[1]['tag']}@example.com"
    for _ in range(3):
        assert_status(forgot(system, email), 202)
    blocked = forgot(system, email)
    assert_status(blocked, 429)
    assert int(blocked.headers["Retry-After"]) > 0
    assert delivery[0] == []


def test_recovery_untrusted_origin(system, delivery):
    assert_status(system[0].post(f"{API}/auth/forgot-password",
                          json={"email": system[1]["employee_email"]}, headers={"Origin": "https://evil.example"}), 403)
    assert delivery[0] == []


@pytest.mark.parametrize("role", ["employee", "manager", "admin"])
def test_profile_self_service(system, role):
    result = assert_status(request(system, "PATCH", "/auth/me", role, json={"full_name": "Updated Name"}), 200)
    assert result["id"] == system[1][role] and result["role"] == role
    assert result["full_name"] == "Updated Name"
    assert "auth_version" not in result and "password_hash" not in result
    assert assert_status(request(system, "GET", "/auth/me", role), 200)["full_name"] == "Updated Name"


@pytest.mark.parametrize("payload", [
    {"full_name": "New", "role": "admin"},
    {"full_name": "New", "email": "new@example.com"},
    {"full_name": "New", "is_active": False},
    {"full_name": "New", "auth_version": 42},
    {"full_name": " "},
])
def test_profile_rejects_unsafe_fields(system, payload):
    assert_status(request(system, "PATCH", "/auth/me", "employee", json=payload), 422)


def test_change_password_requires_current_and_revokes(system, delivery):
    data, _ = login(system)
    raw = token_for(system, delivery)
    path = "/auth/change-password"
    assert_status(request(system, "POST", path, "employee", json={"current_password": "incorrect", "new_password": NEW}), 400)
    assert_status(request(system, "POST", path, "employee", json={"current_password": PASSWORD, "new_password": PASSWORD}), 422)
    assert_status(request(system, "POST", path, "employee", json={"current_password": PASSWORD, "new_password": NEW}), 204)
    assert_status(request(system, "GET", "/auth/me", "employee"), 401)
    assert_status(reset(system, raw), 400)
    assert delivery[1] == [system[1]["employee_email"]]
    assert_status(system[0].get(f"{API}/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"}), 401)


def test_change_password_rate_limit(system, delivery, monkeypatch):
    monkeypatch.setattr(recovery, "change_account_limit", 1)
    payload = {"current_password": "incorrect", "new_password": NEW}
    assert_status(request(system, "POST", "/auth/change-password", "employee", json=payload), 400)
    assert_status(request(system, "POST", "/auth/change-password", "employee", json=payload), 429)


def test_logout_all_old_access_and_link(system, delivery):
    raw = token_for(system, delivery)
    login(system)
    assert_status(request(system, "POST", "/auth/logout-all", "employee"), 204)
    assert_status(request(system, "GET", "/auth/me", "employee"), 401)
    assert_status(reset(system, raw), 400)
    data, _ = login(system)
    assert decode_token(data["access_token"], "access")["ver"] == 1


def test_email_change_invalidates_previous_reset_and_access(system, delivery):
    raw = token_for(system, delivery)
    assert_status(request(system, "PATCH", f"/users/{system[1]['employee']}", "admin",
                          json={"email": f"updated-{system[1]['tag']}@example.com"}), 200)
    assert_status(reset(system, raw), 400)
    assert_status(request(system, "GET", "/auth/me", "employee"), 401)


def test_reactivation_does_not_restore_previous_access(system, delivery):
    raw = token_for(system, delivery)
    path = f"/users/{system[1]['employee']}"
    assert_status(request(system, "DELETE", path, "admin"), 200)
    assert_status(request(system, "PATCH", path, "admin", json={"is_active": True}), 200)
    assert_status(request(system, "GET", "/auth/me", "employee"), 401)
    assert_status(reset(system, raw), 400)


@pytest.mark.parametrize("path,payload", [
    ("/auth/change-password", {"current_password": PASSWORD, "new_password": NEW}),
    ("/auth/logout-all", None),
    ("/auth/me", {"full_name": "Changed"}),
])
def test_protected_account_endpoints(system, path, payload):
    assert_status(request(system, "PATCH" if path.endswith("/me") else "POST", path, json=payload), 401)


def test_legacy_signed_token_defaults_to_version_zero():
    raw, _ = create_token(1, "access")
    claims = jwt.decode(raw, options={"verify_signature": False})
    claims.pop("ver")
    sign = lambda c: jwt.encode(c, settings.JWT_SECRET_KEY.get_secret_value(), algorithm=settings.JWT_ALGORITHM)
    assert decode_token(sign(claims), "access")["ver"] == 0
    for bad in (True, -1, "1", 2**63):
        with pytest.raises(JWTError):
            decode_token(sign({**claims, "ver": bad}), "access")


def test_recovery_config(tmp_path, monkeypatch):
    prod = SimpleNamespace(APP_ENV="production")
    dev = SimpleNamespace(APP_ENV="development")
    security = SimpleNamespace(public_origin="https://timesheet.example")
    local = RecoveryPolicy(delivery="local", public_origin="http://localhost:5173", outbox_directory=tmp_path)
    validate_recovery(dev, local, security)
    with pytest.raises(ValueError):
        validate_recovery(prod, local, security)
    with pytest.raises(ValueError):
        validate_recovery(dev, RecoveryPolicy(delivery="local", public_origin="http://evil.example"), security)
    smtp = RecoveryPolicy(delivery="smtp", public_origin=security.public_origin, smtp_host="smtp.example.com",
                          smtp_sender="sender@example.com")
    validate_recovery(prod, smtp, security)
    with pytest.raises(ValueError):
        validate_recovery(prod, smtp.model_copy(update={"public_origin": "https://evil.example"}), security)
    monkeypatch.setenv("RECOVERY_SMTP_PORT", "465")
    assert RecoveryPolicy().smtp_port == 465
    with pytest.raises(ValidationError):
        RecoveryPolicy(smtp_port=25)


def test_local_email_does_not_log_token(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(recovery, "delivery", "local")
    monkeypatch.setattr(recovery, "outbox_directory", tmp_path)
    monkeypatch.setattr(recovery, "public_origin", "http://localhost:5173")
    token = secrets.token_urlsafe(32)
    recovery_mail.send_reset_email("employee@example.com", token)
    paths = list(tmp_path.glob("*.eml"))
    assert len(paths) == 1 and token not in paths[0].name
    message = BytesParser(policy=email_policy.default).parsebytes(paths[0].read_bytes())
    assert f"http://localhost:5173/reset-password#token={token}" in message.get_content()
    assert token not in caplog.text
    if os.name == "posix":
        assert paths[0].stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("port", [465, 587])
def test_smtp_verifies_tls_before_login(monkeypatch, port):
    monkeypatch.setattr(recovery, "delivery", "smtp")
    monkeypatch.setattr(recovery, "smtp_port", port)
    monkeypatch.setattr(recovery, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(recovery, "smtp_sender", "sender@example.com")
    monkeypatch.setattr(recovery, "smtp_username", "user")
    monkeypatch.setattr(recovery, "smtp_password", SecretStr("test-only"))
    transport = MagicMock()
    smtp = transport.return_value.__enter__.return_value
    monkeypatch.setattr(recovery_mail.smtplib, "SMTP_SSL" if port == 465 else "SMTP", transport)
    recovery_mail.send_password_changed("employee@example.com")
    smtp.login.assert_called_once()
    smtp.send_message.assert_called_once()
    context = transport.call_args.kwargs["context"] if port == 465 else smtp.starttls.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == recovery_mail.ssl.CERT_REQUIRED
    if port == 587:
        assert [call[0] for call in smtp.method_calls].index("starttls") < [call[0] for call in smtp.method_calls].index("login")


def test_purge_only_expired(hashed_password):
    # Disposable SQLite regardless of RUN_API_DB_TESTS.
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    PasswordResetToken.__table__.create(engine)
    with Session(engine) as db:
        user = User(full_name="Purge fixture", email="purge@example.com", password_hash=hashed_password)
        db.add(user)
        db.flush()
        first, second = [token_digest(secrets.token_urlsafe(32)) for _ in range(2)]
        db.add_all([
            PasswordResetToken(user_id=user.id, token_hash=first, issued_version=0,
                               expires_at=utc_now() - timedelta(minutes=1)),
            PasswordResetToken(user_id=user.id, token_hash=second, issued_version=0,
                               expires_at=utc_now() + timedelta(minutes=1)),
        ])
        db.commit()
        assert purge_expired(db, utc_now(), 1, 5) == 1
        assert db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == second))
    engine.dispose()


@pytest.mark.skipif(os.environ.get("RUN_API_DB_TESTS") != "1", reason="Requires local MySQL row locking")
def test_concurrent_reset_only_one_wins(hashed_password):
    # New unique test employee only; never reset or delete a real account.
    if (settings.APP_ENV not in ("development", "testing") or
            settings.DB_HOST != "127.0.0.1" or settings.DB_NAME != "timesheet_db"):
        pytest.fail("Concurrency test requires local development MySQL")
    user_id = None
    try:
        with Session(mysql_engine, expire_on_commit=False) as db:
            user = User(full_name="Concurrent reset fixture", email=f"reset-race-{uuid4().hex}@example.com",
                        password_hash=hashed_password)
            db.add(user)
            db.commit()
            user_id = user.id
            email = user.email
            raw = account.issue_reset(db, email)[1]
        barrier = Barrier(2)

        def attempt():
            with Session(mysql_engine) as db:
                barrier.wait(timeout=10)
                try:
                    account.reset_password(db, raw, NEW)
                    return 204
                except HTTPException as exc:
                    db.rollback()
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            assert sorted(f.result(timeout=30) for f in futures) == [204, 400]
        with Session(mysql_engine) as db:
            assert db.get(User, user_id).auth_version == 1
            assert db.scalar(select(PasswordResetToken).where(
                PasswordResetToken.user_id == user_id)).consumed_at is not None
    finally:
        if user_id is not None:
            with Session(mysql_engine) as db:
                db.execute(delete(AuditLog).where(AuditLog.actor_id == user_id))
                db.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
                db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user_id))
                db.execute(delete(User).where(User.id == user_id))
                db.commit()


def test_migration_preserves_users():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0004_password_recovery.py"
    spec = importlib.util.spec_from_file_location("phase73_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0003_auth_throttle"
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name VARCHAR(150))"))
        connection.execute(text("INSERT INTO users VALUES (1, 'Existing Employee')"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.execute(text("SELECT full_name, auth_version FROM users")).one() == ("Existing Employee", 0)
            assert "password_reset_tokens" in inspect(connection).get_table_names()
            assert {i["name"] for i in inspect(connection).get_indexes("password_reset_tokens")} == {
                "ix_password_reset_tokens_user_id", "ix_password_reset_tokens_expires_at"}
            migration.downgrade()
            assert connection.execute(text("SELECT full_name FROM users")).scalar() == "Existing Employee"
            assert "password_reset_tokens" not in inspect(connection).get_table_names()
    engine.dispose()


def test_mysql_migration_ddl():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0004_password_recovery.py"
    spec = importlib.util.spec_from_file_location("phase73_mysql_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    output = io.StringIO()
    with Operations.context(MigrationContext.configure(
        dialect=mysql.dialect(), opts={"as_sql": True, "output_buffer": output},
    )):
        migration.upgrade()
    ddl = output.getvalue()
    assert "ALTER TABLE users ADD COLUMN auth_version BIGINT" in ddl
    assert "CREATE TABLE password_reset_tokens" in ddl
    assert "FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT" in ddl
    assert "ENGINE=InnoDB" in ddl
