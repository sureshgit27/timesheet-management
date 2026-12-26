"""API integration contracts with an isolated database and real JWTs.

SQLite validates service logic and relational constraints. Set RUN_API_DB_TESTS=1
to run the same suite against local migrated MySQL with rollback-only fixtures.
Concurrent multi-connection locking still requires separate verification.
"""
from datetime import date
from decimal import Decimal
import os
from threading import Lock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.security import create_token, hash_password
from app.db.base import Base
from app.db.session import get_db, engine as mysql_engine
from app.main import create_app
from app.models import Client, Project, ProjectAssignment, RefreshToken, Task, User, UserRole
from app.api.v1.endpoints.auth import CSRF_NAME, REFRESH_NAME

API = settings.API_V1_PREFIX
PASSWORD = "Testing-only-Password-2026"


@pytest.fixture(scope="module")
def hashed_password():
    return hash_password(PASSWORD)


@pytest.fixture
def system(hashed_password):
    use_mysql = os.environ.get("RUN_API_DB_TESTS") == "1"
    tag = uuid4().hex[:12]
    mutex = Lock()
    if use_mysql:
        if (
            settings.APP_ENV not in ("development", "testing")
            or settings.DB_HOST != "127.0.0.1"
            or settings.DB_NAME != "timesheet_db"
        ):
            pytest.fail("API integration tests require local development MySQL")
        connection = mysql_engine.connect()
        outer = connection.begin()
        bind = connection
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(engine, "connect")
        def setup(dbapi_connection, _):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
            dbapi_connection.create_function(
                "WEEKDAY", 1, lambda value: date.fromisoformat(value).weekday(), deterministic=True,
            )

        Base.metadata.create_all(engine)
        bind = engine

    def session():
        return Session(
            bind=bind, expire_on_commit=False, autoflush=False,
            join_transaction_mode="create_savepoint",
        )

    try:
        with session() as db:
            admin = User(full_name="Administrator", email=f"admin-{tag}@example.com",
                         password_hash=hashed_password, role=UserRole.ADMIN)
            manager = User(full_name="Manager One", email=f"manager-{tag}@example.com",
                           password_hash=hashed_password, role=UserRole.MANAGER)
            other_manager = User(full_name="Manager Two", email=f"manager2-{tag}@example.com",
                                 password_hash=hashed_password, role=UserRole.MANAGER)
            employee = User(full_name="Employee One", email=f"employee-{tag}@example.com",
                            password_hash=hashed_password, manager=manager)
            other = User(full_name="Employee Two", email=f"employee2-{tag}@example.com",
                         password_hash=hashed_password, manager=other_manager)
            client = Client(name=f"Test Client {tag}")
            db.add_all([admin, manager, other_manager, employee, other, client])
            db.flush()
            project = Project(code=f"P1-{tag}", name="Billable", client_id=client.id,
                              manager_id=manager.id, hourly_rate=Decimal("1000.00"))
            project2 = Project(code=f"P2-{tag}", name="Internal", manager_id=other_manager.id,
                               is_billable=False)
            db.add_all([project, project2])
            db.flush()
            task = Task(project_id=project.id, name="Development")
            task2 = Task(project_id=project.id, name="Testing")
            wrong_task = Task(project_id=project2.id, name="Meeting")
            db.add_all([task, task2, wrong_task,
                        ProjectAssignment(project_id=project.id, employee_id=employee.id),
                        ProjectAssignment(project_id=project2.id, employee_id=other.id)])
            db.flush()
            ids = {k: obj.id for k, obj in {
                "admin": admin, "manager": manager, "other_manager": other_manager,
                "employee": employee, "other": other, "client": client,
                "project": project, "project2": project2, "task": task,
                "task2": task2, "wrong_task": wrong_task,
            }.items()}
            ids["tag"] = tag
            ids["employee_email"] = employee.email
            db.commit()

        app = create_app()

        def override_db():
            # Each API request is serial in these tests. The lock prevents
            # overlapping DBAPI use of the shared rollback-only connection.
            with mutex, session() as db:
                try:
                    yield db
                except Exception:
                    db.rollback()
                    raise

        app.dependency_overrides[get_db] = override_db
        headers = {}
        for role in ("admin", "manager", "other_manager", "employee", "other"):
            token, _ = create_token(ids[role], "access")
            headers[role] = {"Authorization": f"Bearer {token}"}
        with TestClient(app) as client:
            yield client, ids, headers, bind
    finally:
        if use_mysql:
            if outer.is_active:
                outer.rollback()
            connection.close()
        else:
            engine.dispose()


def request(system, method, path, role=None, **kwargs):
    client, _, headers, _ = system
    return client.request(method, f"{API}{path}", headers=headers[role] if role else {}, **kwargs)


def assert_status(response, status):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def create_sheet(system, role="employee", week="2026-12-21"):
    return assert_status(request(system, "POST", "/timesheets", role, json={"week_start": week}), 201)


def data_entry(system, *, project=None, task=None, day=0, hours="7.50"):
    _, ids, _, _ = system
    return {"project_id": project or ids["project"], "task_id": task or ids["task"],
            "day_index": day, "hours": hours, "notes": "Work completed"}


def save(system, sheet, entries, role="employee"):
    return request(system, "PUT", f"/timesheets/{sheet['id']}/entries", role, json={"entries": entries})


def submit(system, sheet, role="employee"):
    return request(system, "POST", f"/timesheets/{sheet['id']}/submit", role)


def login(system):
    client = system[0]
    r = client.post(f"{API}/auth/login", json={"email": system[1]["employee_email"], "password": PASSWORD})
    return assert_status(r, 200), r


def test_openapi_has_routes(system):
    response = system[0].get("/openapi.json")
    paths = assert_status(response, 200)["paths"]
    for route in ("/auth/login", "/auth/refresh", "/projects", "/timesheets",
                  "/approvals/pending", "/users", "/clients"):
        assert API + route in paths


@pytest.mark.parametrize("path", ["/auth/me", "/users", "/clients", "/projects", "/timesheets", "/approvals/pending"])
def test_unauthenticated_denied(system, path):
    assert_status(request(system, "GET", path), 401)


def test_registration_employee_only(system):
    payload = {"full_name": "New Employee", "email": f"new-{system[1]['tag']}@example.com", "password": PASSWORD}
    assert_status(request(system, "POST", "/auth/register", json={**payload, "role": "admin"}), 422)
    user = assert_status(request(system, "POST", "/auth/register", json=payload), 201)
    assert user["role"] == "employee"
    assert user["manager_id"] is None
    assert "password_hash" not in user
    assert_status(request(system, "POST", "/auth/register", json={**payload, "email": payload["email"].upper()}), 409)


def test_password_validation_redacts_input(system):
    r = request(system, "POST", "/auth/register",
                json={"full_name": "Test", "email": "new@example.com", "password": "secret123"})
    assert_status(r, 422)
    assert "secret123" not in r.text


def test_wrong_password(system):
    assert_status(request(system, "POST", "/auth/login",
                          json={"email": system[1]["employee_email"], "password": "wrong"}), 401)


def test_login_access_and_cookies(system):
    data, response = login(system)
    assert "refresh_token" not in data
    assert data["token_type"] == "bearer"
    cookie_headers = response.headers.get_list("set-cookie")
    assert any(REFRESH_NAME in header and "HttpOnly" in header for header in cookie_headers)
    assert any(CSRF_NAME in header for header in cookie_headers)
    r = system[0].get(f"{API}/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert assert_status(r, 200)["role"] == "employee"


def test_refresh_csrf_origin_and_rotation(system):
    data, response = login(system)
    client = system[0]
    old = response.cookies.get(REFRESH_NAME)
    csrf = data["csrf_token"]
    assert_status(client.post(f"{API}/auth/refresh"), 403)
    assert_status(client.post(f"{API}/auth/refresh",
        headers={"X-CSRF-Token": csrf, "Origin": "https://untrusted.example"}), 403)
    rotated = client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert_status(rotated, 200)
    assert rotated.cookies.get(REFRESH_NAME) != old
    with Session(system[3], join_transaction_mode="create_savepoint") as db:
        records = db.scalars(select(RefreshToken).where(RefreshToken.user_id == system[1]["employee"])).all()
        assert len(records) == 2
        assert sum(record.revoked_at is not None for record in records) == 1
        assert all(record.token_hash != old for record in records)


def test_refresh_reuse_revokes_family(system):
    data, response = login(system)
    client = system[0]
    csrf = data["csrf_token"]
    old = response.cookies.get(REFRESH_NAME)
    rotated = client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert_status(rotated, 200)
    new = rotated.cookies.get(REFRESH_NAME)
    def send(raw):
        return client.post(f"{API}/auth/refresh", headers={
            "X-CSRF-Token": csrf, "Cookie": f"{REFRESH_NAME}={raw}; {CSRF_NAME}={csrf}",
        })
    assert_status(send(old), 401)
    assert_status(send(new), 401)


def test_logout_revokes_refresh(system):
    data, response = login(system)
    csrf, refresh = data["csrf_token"], response.cookies.get(REFRESH_NAME)
    r = system[0].post(f"{API}/auth/logout", headers={"X-CSRF-Token": csrf})
    assert_status(r, 204)
    assert_status(system[0].post(f"{API}/auth/refresh", headers={
        "X-CSRF-Token": csrf, "Cookie": f"{REFRESH_NAME}={refresh}; {CSRF_NAME}={csrf}",
    }), 401)


def test_refresh_not_access_token(system):
    _, response = login(system)
    token = response.cookies.get(REFRESH_NAME)
    r = system[0].get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert_status(r, 401)


def test_employee_cannot_administer(system):
    assert_status(request(system, "GET", "/users", "employee"), 403)
    assert_status(request(system, "GET", "/clients", "employee"), 403)
    assert_status(request(system, "POST", "/projects", "employee", json={
        "code": "X", "name": "Blocked", "manager_id": system[1]["manager"],
    }), 403)


def test_manager_lists_only_team(system):
    data = assert_status(request(system, "GET", "/users", "manager"), 200)
    assert [u["id"] for u in data["items"]] == [system[1]["employee"]]
    assert_status(request(system, "GET", f"/users/{system[1]['other']}", "manager"), 404)


def test_admin_creates_employee_and_manager_roles(system):
    payload = {"full_name": "Another", "email": f"another-{system[1]['tag']}@example.com", "password": PASSWORD,
               "role": "employee", "manager_id": system[1]["manager"]}
    result = assert_status(request(system, "POST", "/users", "admin", json=payload), 201)
    assert result["manager_id"] == system[1]["manager"]
    assert_status(request(system, "POST", "/users", "manager", json=payload), 403)
    assert_status(request(system, "PATCH", f"/users/{result['id']}", "admin", json={"role": "admin"}), 422)


def test_deactivation_disables_access(system):
    assert_status(request(system, "DELETE", f"/users/{system[1]['employee']}", "admin"), 200)
    assert_status(request(system, "GET", "/auth/me", "employee"), 401)


def test_manager_deactivation_blocked(system):
    assert_status(request(system, "DELETE", f"/users/{system[1]['manager']}", "admin"), 409)


def test_client_crud_and_conflicts(system):
    x = assert_status(request(system, "POST", "/clients", "admin", json={"name": f"New Client {system[1]['tag']}" }), 201)
    assert_status(request(system, "POST", "/clients", "admin", json={"name": f"New Client {system[1]['tag']}" }), 409)
    assert assert_status(request(system, "PATCH", f"/clients/{x['id']}", "admin", json={"notes": "Updated"}), 200)["notes"] == "Updated"
    assert assert_status(request(system, "DELETE", f"/clients/{x['id']}", "admin"), 200)["is_active"] is False
    assert_status(request(system, "DELETE", f"/clients/{system[1]['client']}", "admin"), 409)


def test_project_permissions_and_rate_mask(system):
    result = assert_status(request(system, "GET", "/projects", "employee"), 200)
    assert [p["id"] for p in result["items"]] == [system[1]["project"]]
    assert result["items"][0]["hourly_rate"] is None
    result = assert_status(request(system, "GET", "/projects", "manager"), 200)
    assert [p["id"] for p in result["items"]] == [system[1]["project"]]
    assert Decimal(result["items"][0]["hourly_rate"]) == Decimal("1000")
    assert_status(request(system, "GET", f"/projects/{system[1]['project2']}", "employee"), 404)
    assert_status(request(system, "PATCH", f"/projects/{system[1]['project2']}", "manager", json={"name": "No"}), 404)


def test_project_task_crud(system):
    ids = system[1]
    p = assert_status(request(system, "POST", "/projects", "admin", json={
        "code": f"P3-{ids['tag']}", "name": "Admin Created", "manager_id": ids["manager"], "hourly_rate": "1200",
    }), 201)
    assert_status(request(system, "PATCH", f"/projects/{p['id']}", "manager",
                          json={"manager_id": ids["other_manager"]}), 403)
    t = assert_status(request(system, "POST", f"/projects/{p['id']}/tasks", "manager",
                              json={"name": "Testing"}), 201)
    assert_status(request(system, "POST", f"/projects/{p['id']}/tasks", "manager",
                          json={"name": "Testing"}), 409)
    assert_status(request(system, "PATCH", f"/projects/{p['id']}/tasks/{t['id']}", "manager",
                          json={"description": "Updated"}), 200)
    assert assert_status(request(system, "DELETE", f"/projects/{p['id']}/tasks/{t['id']}", "manager"), 200)["is_active"] is False
    assert assert_status(request(system, "DELETE", f"/projects/{p['id']}", "manager"), 200)["status"] == "archived"


def test_assignment_permissions(system):
    ids = system[1]
    r = request(system, "POST", f"/projects/{ids['project']}/assignments", "manager",
                json={"employee_id": ids["other"]})
    assert_status(r, 403)
    r = request(system, "POST", f"/projects/{ids['project']}/assignments", "admin",
                json={"employee_id": ids["other"]})
    assert assert_status(r, 200)["is_active"] is True
    r = request(system, "DELETE", f"/projects/{ids['project']}/assignments/{ids['other']}", "manager")
    assert assert_status(r, 200)["is_active"] is False


def test_week_start_duplicate_and_ownership(system):
    assert_status(request(system, "POST", "/timesheets", "employee", json={"week_start": "2026-12-22"}), 422)
    sheet = create_sheet(system)
    assert_status(request(system, "POST", "/timesheets", "employee", json={"week_start": sheet["week_start"]}), 409)
    assert_status(request(system, "GET", f"/timesheets/{sheet['id']}", "other"), 404)
    assert_status(request(system, "POST", "/timesheets", "manager", json={"week_start": "2026-12-21"}), 403)
    assert_status(submit(system, sheet), 422)


@pytest.mark.parametrize("hours", ["0", "-1", "24.01", "7.123"])
def test_invalid_entry_hours(system, hours):
    sheet = create_sheet(system)
    assert_status(save(system, sheet, [data_entry(system, hours=hours)]), 422)


def test_daily_total_and_duplicate_validation(system):
    sheet = create_sheet(system)
    e = data_entry(system, hours="20")
    second = data_entry(system, task=system[1]["task2"], hours="5")
    assert_status(save(system, sheet, [e, second]), 422)
    assert_status(save(system, sheet, [e, e]), 422)


def test_assignment_and_task_validation(system):
    sheet = create_sheet(system)
    ids = system[1]
    wrong = data_entry(system, task=ids["wrong_task"])
    other = data_entry(system, project=ids["project2"], task=ids["wrong_task"])
    assert_status(save(system, sheet, [wrong]), 422)
    assert_status(save(system, sheet, [other]), 422)


def test_replace_is_atomic_and_clear(system):
    sheet = create_sheet(system)
    assert Decimal(assert_status(save(system, sheet, [data_entry(system)]), 200)["total_hours"]) == Decimal("7.50")
    assert_status(save(system, sheet, [data_entry(system, task=system[1]["wrong_task"])]), 422)
    existing = assert_status(request(system, "GET", f"/timesheets/{sheet['id']}", "employee"), 200)
    assert Decimal(existing["total_hours"]) == Decimal("7.50")
    cleared = assert_status(save(system, sheet, []), 200)
    assert Decimal(cleared["total_hours"]) == 0
    assert cleared["entries"] == []


def test_weekly_overtime_warning(system):
    sheet = create_sheet(system)
    hours = [data_entry(system, day=day, hours="9") for day in range(5)]
    result = assert_status(save(system, sheet, hours), 200)
    assert result["weekly_warning"] is True
    assert Decimal(result["total_hours"]) == 45
    assert assert_status(submit(system, sheet), 200)["status"] == "submitted"


def test_inactive_assignment_prevents_submission(system):
    sheet = create_sheet(system)
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    ids = system[1]
    assert_status(request(system, "DELETE", f"/projects/{ids['project']}/assignments/{ids['employee']}", "manager"), 200)
    assert_status(submit(system, sheet), 422)


def test_submission_requires_reporting_manager(system):
    sheet = create_sheet(system)
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    assert_status(request(system, "PATCH", f"/users/{system[1]['employee']}", "admin", json={"manager_id": None}), 200)
    assert_status(submit(system, sheet), 409)


def test_full_reject_resubmit_approve_workflow(system):
    sheet = create_sheet(system)
    sid = sheet["id"]
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    submitted = assert_status(submit(system, sheet), 200)
    assert submitted["status"] == "submitted"
    assert submitted["approver_id"] == system[1]["manager"]
    assert_status(save(system, sheet, []), 409)
    assert_status(submit(system, sheet), 409)
    assert_status(request(system, "POST", f"/approvals/{sid}/approve", "employee"), 403)
    assert_status(request(system, "POST", f"/approvals/{sid}/approve", "admin"), 403)
    assert_status(request(system, "POST", f"/approvals/{sid}/approve", "other_manager"), 404)
    pending = assert_status(request(system, "GET", "/approvals/pending", "manager"), 200)
    assert [x["id"] for x in pending["items"]] == [sid]
    assert_status(request(system, "POST", f"/approvals/{sid}/reject", "manager", json={"comment": "  "}), 422)
    rejected = assert_status(request(system, "POST", f"/approvals/{sid}/reject", "manager",
                                    json={"comment": "Please correct Friday"}), 200)
    assert rejected["status"] == "rejected"
    assert rejected["approval_events"][-1]["comment"] == "Please correct Friday"
    assert_status(save(system, sheet, [data_entry(system, day=4, hours="8")]), 200)
    assert_status(submit(system, sheet), 200)
    approved = assert_status(request(system, "POST", f"/approvals/{sid}/approve", "manager"), 200)
    assert approved["status"] == "approved"
    assert [e["action"] for e in approved["approval_events"]] == ["submitted", "rejected", "submitted", "approved"]
    assert_status(save(system, sheet, []), 409)
    assert_status(request(system, "POST", f"/approvals/{sid}/approve", "manager"), 409)


def test_approver_snapshot_and_rate_history(system):
    sheet = create_sheet(system)
    ids = system[1]
    assert_status(save(system, sheet, [data_entry(system)]), 200)
    assert_status(request(system, "PATCH", f"/projects/{ids['project']}", "admin", json={"hourly_rate": "1250"}), 200)
    assert_status(submit(system, sheet), 200)
    assert_status(request(system, "PATCH", f"/projects/{ids['project']}", "admin", json={"hourly_rate": "1500"}), 200)
    assert_status(request(system, "PATCH", f"/users/{ids['employee']}", "admin", json={"manager_id": ids["other_manager"]}), 200)
    r = assert_status(request(system, "GET", f"/timesheets/{sheet['id']}", "manager"), 200)
    assert Decimal(r["entries"][0]["hourly_rate"]) == Decimal("1250")
    assert_status(request(system, "GET", f"/timesheets/{sheet['id']}", "other_manager"), 404)
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/reject", "manager", json={"comment": "Fix notes"}), 200)
    resubmitted = assert_status(submit(system, sheet), 200)
    assert resubmitted["approver_id"] == ids["other_manager"]
    assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "manager"), 404)
    approved = assert_status(request(system, "POST", f"/approvals/{sheet['id']}/approve", "other_manager"), 200)
    assert Decimal(approved["entries"][0]["hourly_rate"]) == Decimal("1500")


def test_employee_access_after_refresh_revocation(system):
    data, response = login(system)
    assert_status(request(system, "DELETE", f"/users/{system[1]['employee']}", "admin"), 200)
    r = system[0].post(f"{API}/auth/refresh", headers={"X-CSRF-Token": data["csrf_token"]})
    assert_status(r, 401)


def test_billable_nonbillable_totals(system):
    ids = system[1]
    assert_status(request(system, "POST", f"/projects/{ids['project2']}/assignments", "admin",
                          json={"employee_id": ids["employee"]}), 200)
    sheet = create_sheet(system)
    result = assert_status(save(system, sheet, [
        data_entry(system, hours="6.25"),
        data_entry(system, project=ids["project2"], task=ids["wrong_task"], hours="1.25"),
    ]), 200)
    assert Decimal(result["total_hours"]) == Decimal("7.50")
    assert Decimal(result["billable_hours"]) == Decimal("6.25")
    assert Decimal(result["non_billable_hours"]) == Decimal("1.25")
    assert Decimal(result["daily_totals"][0]) == Decimal("7.50")


def test_project_date_range_prevents_outside_entry(system):
    ids = system[1]
    assert_status(request(system, "PATCH", f"/projects/{ids['project']}", "admin",
                          json={"start_date": "2026-12-28"}), 200)
    sheet = create_sheet(system)
    assert_status(save(system, sheet, [data_entry(system)]), 422)


def test_forged_signature_rejected(system):
    import jwt

    token = system[2]["employee"]["Authorization"].split(" ", 1)[1]
    claims = jwt.decode(token, options={"verify_signature": False})
    forged = jwt.encode(claims, "uninvolved-test-signing-key", algorithm="HS256")
    r = system[0].get(f"{API}/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert_status(r, 401)


def test_expired_access_token_rejected(system):
    import jwt

    token = system[2]["employee"]["Authorization"].split(" ", 1)[1]
    claims = jwt.decode(token, options={"verify_signature": False})
    claims["iat"] = 1
    claims["exp"] = 2
    expired = jwt.encode(claims, settings.JWT_SECRET_KEY.get_secret_value(),
                         algorithm=settings.JWT_ALGORITHM)
    r = system[0].get(f"{API}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert_status(r, 401)


def test_clients_cannot_supply_billing_snapshots(system):
    sheet = create_sheet(system)
    forged = {**data_entry(system), "hourly_rate": "1.00", "is_billable": False}
    assert_status(save(system, sheet, [forged]), 422)
