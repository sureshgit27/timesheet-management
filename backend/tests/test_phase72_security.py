"""Security policy, migration, throttling, and HTTP behavior.

RUN_API_DB_TESTS=1 exercises endpoint tests on migrated local MySQL.
A separate concurrency test commits only unique synthetic, expiring buckets
and removes exactly those buckets in finally.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, inspect, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

if __package__:
    from .test_phase3_api import system, hashed_password, PASSWORD, API, assert_status, login
else:
    from test_phase3_api import system, hashed_password, PASSWORD, API, assert_status, login

from app.core.config import settings
from app.core.security_policy import SecurityPolicy, https_host, policy, registration_enabled, validate_production
from app.main import create_app
from app.models.auth_rate_limit import AuthRateLimit
from app.services import auth_throttle as throttle

MYSQL = os.environ.get("RUN_API_DB_TESTS") == "1"


def production_config(**changes):
    result = SimpleNamespace(
        APP_ENV="production", DEBUG=False, CORS_ORIGINS=["https://timesheet.example"],
        JWT_ALGORITHM="HS256",
        JWT_SECRET_KEY=SecretStr("qa-strong-fixture-a2C4d6E8x0Y2z4W6p8Q0r2S4t6"),
        ACCESS_TOKEN_EXPIRE_MINUTES=15, REFRESH_TOKEN_EXPIRE_DAYS=7,
    )
    for field, value in changes.items():
        setattr(result, field, value)
    return result


def rules(**changes):
    return SecurityPolicy(_env_file=None, public_origin="https://timesheet.example", **changes)


def test_production_policy_and_local_defaults():
    assert validate_production(production_config(), rules()) == "timesheet.example"
    assert registration_enabled(production_config(), rules()) is False
    assert registration_enabled(SimpleNamespace(APP_ENV="development"), rules()) is True
    assert registration_enabled(SimpleNamespace(APP_ENV="development"), rules(public_registration=False)) is False


@pytest.mark.parametrize("origin", [
    None, "http://timesheet.example", "https://*.example",
    "https://timesheet.example/path", "https://user@timesheet.example",
    "https://timesheet.example:bad", "https://timesheet.example:443",
    "https://timesheet.example?x=1",
])
def test_invalid_https_origins(origin):
    with pytest.raises(ValueError):
        https_host(origin)


@pytest.mark.parametrize("changes", [
    {"DEBUG": True},
    {"CORS_ORIGINS": ["*"]},
    {"CORS_ORIGINS": ["http://localhost:5173"]},
    {"JWT_ALGORITHM": "none"},
    {"JWT_SECRET_KEY": SecretStr("short-secret")},
    {"JWT_SECRET_KEY": SecretStr("change-me-long-placeholder-secret-1234567890")},
    {"ACCESS_TOKEN_EXPIRE_MINUTES": 31},
    {"REFRESH_TOKEN_EXPIRE_DAYS": 31},
])
def test_insecure_production_config_is_rejected(changes):
    with pytest.raises(ValueError):
        validate_production(production_config(**changes), rules())


def test_production_cannot_opt_into_public_signup():
    with pytest.raises(ValueError):
        validate_production(production_config(), rules(public_registration=True))


def test_open_policy_and_security_headers(system, monkeypatch):
    monkeypatch.setattr(policy, "public_registration", True)
    response = system[0].get(f"{API}/auth/policy")
    assert assert_status(response, 200) == {"registration_enabled": True}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "strict-transport-security" not in response.headers


def test_closed_policy_denies_registration_without_blocking_login(system, monkeypatch):
    monkeypatch.setattr(policy, "public_registration", False)
    client, ids, _, _ = system
    assert assert_status(client.get(f"{API}/auth/policy"), 200) == {"registration_enabled": False}
    assert_status(client.post(f"{API}/auth/register", json={
        "full_name": "New User", "email": f"new-{ids['tag']}@example.com", "password": PASSWORD,
    }), 403)
    login(system)


def test_login_account_throttle_survives_failed_requests(system, monkeypatch):
    monkeypatch.setattr(policy, "login_account_limit", 2)
    monkeypatch.setattr(policy, "login_ip_limit", 20)
    # Fixed clock prevents window-boundary flakiness; does not change JWT clock.
    monkeypatch.setattr(throttle, "time", SimpleNamespace(time=lambda: 1_800_000_001.0))
    client, ids, _, _ = system
    credentials = {"email": ids["employee_email"], "password": "wrong-password"}
    for _ in range(2):
        assert_status(client.post(f"{API}/auth/login", json=credentials), 401)
    blocked = client.post(f"{API}/auth/login", json={**credentials, "password": PASSWORD},
                          headers={"Origin": str(settings.CORS_ORIGINS[0])})
    assert_status(blocked, 429)
    assert 1 <= int(blocked.headers["retry-after"]) <= policy.login_window_seconds
    assert "retry-after" in blocked.headers
    assert "retry-after" in blocked.headers.get("access-control-expose-headers", "").lower()
    with Session(bind=system[3], join_transaction_mode="create_savepoint") as db:
        rows = db.scalars(select(AuthRateLimit)).all()
        assert any(row.attempts == 3 for row in rows)
        assert all(len(row.bucket_key) == 64 and ids["employee_email"] not in row.bucket_key for row in rows)


def test_ip_limit_ignores_raw_forwarded_headers(system, monkeypatch):
    monkeypatch.setattr(policy, "login_ip_limit", 2)
    monkeypatch.setattr(policy, "login_account_limit", 10)
    monkeypatch.setattr(throttle, "time", SimpleNamespace(time=lambda: 1_800_003_001.0))
    client, ids, _, _ = system
    for n in range(3):
        response = client.post(f"{API}/auth/login", json={
            "email": f"unknown-{ids['tag']}-{n}@example.com", "password": "wrong-password",
        }, headers={"X-Forwarded-For": f"192.0.2.{n+1}"})
        assert_status(response, 401 if n < 2 else 429)


def test_register_rate_limit_in_development(system, monkeypatch):
    monkeypatch.setattr(policy, "public_registration", True)
    monkeypatch.setattr(policy, "register_ip_limit", 1)
    monkeypatch.setattr(throttle, "time", SimpleNamespace(time=lambda: 1_800_004_001.0))
    client, ids, _, _ = system
    for n in range(2):
        response = client.post(f"{API}/auth/register", json={
            "full_name": "Test User", "email": f"register-{ids['tag']}-{n}@example.com",
            "password": PASSWORD,
        })
        assert_status(response, 201 if n == 0 else 429)


def test_refresh_rate_limit(system, monkeypatch):
    monkeypatch.setattr(policy, "refresh_ip_limit", 1)
    monkeypatch.setattr(throttle, "time", SimpleNamespace(time=lambda: 1_800_008_001.0))
    data, _ = login(system)
    client = system[0]
    headers = {"X-CSRF-Token": data["csrf_token"]}
    assert_status(client.post(f"{API}/auth/refresh", headers=headers), 200)
    assert_status(client.post(f"{API}/auth/refresh", headers=headers), 429)


def test_fixed_windows_and_saturation(system):
    identifier = "unit-" + uuid4().hex
    with Session(bind=system[3], join_transaction_mode="create_savepoint") as db:
        assert throttle.consume(db, "test", identifier, 2, 60, now=120.0) is None
        assert throttle.consume(db, "test", identifier, 2, 60, now=121.0) is None
        assert throttle.consume(db, "test", identifier, 2, 60, now=122.0) == 58
        assert throttle.consume(db, "test", identifier, 2, 60, now=179.5) == 1
        key = throttle.bucket_key("test", identifier, 2, 60)
        assert db.get(AuthRateLimit, key).attempts == 3
        assert throttle.consume(db, "test", identifier, 2, 60, now=180.0) is None
        db.rollback()


@pytest.mark.parametrize("host,wanted", [
    ("192.0.2.1", "192.0.2.1"), ("::ffff:192.0.2.1", "192.0.2.1"),
    ("2001:db8:1:2::1", "2001:db8:1:2::/64"), ("testclient", "unknown"),
])
def test_peer_normalization(host, wanted):
    assert throttle.client_identity(SimpleNamespace(client=SimpleNamespace(host=host))) == wanted


def test_production_http_guards_and_origin(monkeypatch):
    config = production_config()
    for key, value in vars(config).items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(policy, "public_origin", "https://timesheet.example")
    monkeypatch.setattr(policy, "public_registration", None)
    app = create_app()
    with TestClient(app, base_url="http://timesheet.example") as plain:
        assert_status(plain.get("/"), 400)
    with TestClient(app, base_url="https://timesheet.example") as secure:
        response = secure.get("/")
        assert_status(response, 200)
        assert response.headers["strict-transport-security"] == "max-age=31536000"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert_status(secure.get("/docs"), 404)
        assert secure.get("/", headers={"Host": "attacker.example"}).status_code == 400
        assert assert_status(secure.get(f"{API}/auth/policy"), 200) == {"registration_enabled": False}
        # No database-dependent action needed to verify origin: invalid origin
        # rejected before throttle, but DB dependency creation itself is lazy.
        assert_status(secure.post(f"{API}/auth/login", json={
            "email": "test@example.com", "password": "test-password",
        }, headers={"Origin": "https://attacker.example"}), 403)



def test_production_login_cookies_and_origin(system, monkeypatch):
    config = production_config()
    for key, value in vars(config).items():
        monkeypatch.setattr(settings, key, value)
    monkeypatch.setattr(policy, "public_origin", "https://timesheet.example")
    monkeypatch.setattr(policy, "public_registration", None)
    app = create_app()
    app.dependency_overrides.update(system[0].app.dependency_overrides)
    login_data = {"email": system[1]["employee_email"], "password": PASSWORD}
    with TestClient(app, base_url="https://timesheet.example") as client:
        assert_status(client.post(f"{API}/auth/login", json=login_data), 403)
        origin = {"Origin": "https://timesheet.example"}
        response = client.post(f"{API}/auth/login", json=login_data, headers=origin)
        data = assert_status(response, 200)
        cookies = response.headers.get_list("set-cookie")
        refresh = next(cookie for cookie in cookies if cookie.startswith("timesheet_refresh="))
        csrf = next(cookie for cookie in cookies if cookie.startswith("timesheet_csrf="))
        assert "secure" in refresh.lower() and "httponly" in refresh.lower()
        assert "secure" in csrf.lower() and "httponly" not in csrf.lower()
        assert "samesite=lax" in refresh.lower() and "samesite=lax" in csrf.lower()
        assert_status(client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": data["csrf_token"]}), 403)
        assert_status(client.post(f"{API}/auth/refresh", headers={**origin, "X-CSRF-Token": data["csrf_token"]}), 200)



def test_rate_limiter_database_failure_does_not_attempt_login(system, monkeypatch):
    from app.services import auth as auth_service

    def unavailable(*_args, **_kwargs):
        raise OperationalError("database", {}, Exception(2006, "unavailable"))
    def never_login(*_args, **_kwargs):
        pytest.fail("Authentication must fail closed when the rate limiter is unavailable.")
    monkeypatch.setattr(throttle, "consume", unavailable)
    monkeypatch.setattr(auth_service, "login", never_login)
    assert_status(system[0].post(f"{API}/auth/login", json={
        "email": system[1]["employee_email"], "password": PASSWORD,
    }), 503)


def test_cleanup_only_deletes_expired_buckets_in_disposable_db():
    from scripts.purge_expired_auth_buckets import purge_expired

    engine = create_engine("sqlite://")
    AuthRateLimit.__table__.create(engine)
    try:
        with Session(engine) as db:
            cutoff = datetime(2030, 1, 1)
            db.add_all([
                AuthRateLimit(bucket_key="a" * 64, attempts=2, expires_at=datetime(2029, 12, 31)),
                AuthRateLimit(bucket_key="b" * 64, attempts=3, expires_at=cutoff),
                AuthRateLimit(bucket_key="c" * 64, attempts=1, expires_at=datetime(2030, 1, 2)),
            ])
            db.commit()
            assert purge_expired(db, cutoff, 1, 1) == 1
            assert purge_expired(db, cutoff, 10, 10) == 1
            assert list(db.scalars(select(AuthRateLimit.bucket_key))) == ["c" * 64]
    finally:
        engine.dispose()


def test_phase72_migration_creates_and_removes_only_new_table():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0003_auth_throttle.py"
    spec = importlib.util.spec_from_file_location("phase72_revision", path)
    revision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(revision)
    assert revision.down_revision == "0002_advanced_reporting"
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            revision.upgrade()
            assert inspect(connection).get_table_names() == ["auth_rate_limits"]
            indexes = inspect(connection).get_indexes("auth_rate_limits")
            assert indexes[0]["name"] == "ix_auth_rate_limits_expires_at"
            revision.downgrade()
            assert not inspect(connection).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.skipif(not MYSQL, reason="Requires migrated local MySQL, separate connections")
def test_mysql_atomic_rate_limit_across_connections():
    from app.db.session import engine

    if (settings.APP_ENV not in ("testing", "development")
            or engine.url.host != "127.0.0.1" or engine.url.database != "timesheet_db"):
        pytest.fail("Concurrent test requires guarded local MySQL.")
    identifier = "parallel-test-" + uuid4().hex
    now = datetime.now(timezone.utc).timestamp()
    seconds, limit, scope = 1800, 3, "phase72-concurrency"
    key = throttle.bucket_key(scope, identifier, int(now // seconds), seconds)
    def worker(_):
        with Session(engine) as session:
            result = throttle.consume(session, scope, identifier, limit, seconds, now=now)
            session.commit()
            return result
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(worker, range(12)))
        assert results.count(None) == limit
        assert all(value is None or value >= 1 for value in results)
    finally:
        with Session(engine) as session:
            session.execute(delete(AuthRateLimit).where(AuthRateLimit.bucket_key == key))
            session.commit()
