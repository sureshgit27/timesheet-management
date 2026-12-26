"""Confirm same-origin proxy, SPA fallback, readiness, login and authorization."""
from __future__ import annotations

import json
from decimal import Decimal
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler

ORIGIN = "http://localhost:8080"
OPEN = build_opener(ProxyHandler({}))


def request(path: str, *, method=None, payload=None, token=None):
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Origin": ORIGIN})
        body = json.dumps(payload).encode()
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(ORIGIN + path, data=body, headers=headers, method=method)
    with OPEN.open(req, timeout=10) as response:
        return response.status, response.headers, response.read()


def check_http() -> None:
    deadline = time.monotonic() + 90
    while True:
        try:
            status, _, data = request("/api/v1/ready")
            if status == 200 and json.loads(data).get("status") == "ready":
                break
        except (URLError, OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            raise RuntimeError("Caddy API readiness did not succeed")
        time.sleep(3)

    for path in ("/", "/timesheets"):
        status, headers, data = request(path)
        if status != 200 or "text/html" not in headers.get("Content-Type", "") or b'id="root"' not in data:
            raise RuntimeError("React SPA route did not serve the application")

    try:
        request("/api/v1/auth/me")
    except HTTPError as exc:
        if exc.code != 401:
            raise RuntimeError("Unexpected anonymous access response") from None
    else:
        raise RuntimeError("Anonymous request was accepted")

    admin = login("ci-smoke@example.com", "admin")
    check_workflow(admin)
    print("Caddy readiness, SPA routing, login, RBAC, approval, reporting and notices verified.")


PASSWORD = "CI-only-Disposable-Password-7.7"


def api_json(method, path, *, payload=None, token=None, expected=200):
    status, _, data = request("/api/v1" + path, method=method, payload=payload, token=token)
    if status != expected:
        raise RuntimeError("Unexpected status in CI API workflow")
    return json.loads(data)


def login(email, role):
    data = api_json("POST", "/auth/login", payload={"email": email, "password": PASSWORD})
    token = data.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Synthetic login failed")
    if api_json("GET", "/auth/me", token=token).get("role") != role:
        raise RuntimeError("RBAC identity check failed")
    return token


def check_workflow(admin):
    # Real API writes target only the newly-created CI database.
    manager = api_json("POST", "/users", token=admin, expected=201, payload={
        "full_name": "CI Manager", "email": "ci-manager@example.com",
        "password": PASSWORD, "role": "manager",
    })
    employee = api_json("POST", "/users", token=admin, expected=201, payload={
        "full_name": "CI Employee", "email": "ci-employee@example.com",
        "password": PASSWORD, "role": "employee", "manager_id": manager["id"],
    })
    client = api_json("POST", "/clients", token=admin, expected=201, payload={"name": "CI Client"})
    project = api_json("POST", "/projects", token=admin, expected=201, payload={
        "code": "CI-SMOKE", "name": "CI Project", "client_id": client["id"],
        "manager_id": manager["id"], "hourly_rate": "100.00",
    })
    manager_token = login("ci-manager@example.com", "manager")
    employee_token = login("ci-employee@example.com", "employee")
    pid = project["id"]
    task = api_json("POST", f"/projects/{pid}/tasks", token=manager_token, expected=201,
                    payload={"name": "CI Task"})
    api_json("POST", f"/projects/{pid}/assignments", token=manager_token,
             payload={"employee_id": employee["id"]})
    week = "2026-12-21"  # Fixed Monday; no clock-dependent assertion.
    sheet = api_json("POST", "/timesheets", token=employee_token, expected=201,
                     payload={"week_start": week})
    sid = sheet["id"]
    saved = api_json("PUT", f"/timesheets/{sid}/entries", token=employee_token, payload={
        "entries": [{"project_id": pid, "task_id": task["id"], "day_index": 0,
                     "hours": "7.50", "notes": "CI synthetic entry"}],
    })
    if Decimal(saved["total_hours"]) != Decimal("7.50"):
        raise RuntimeError("Unexpected saved hours")
    submitted = api_json("POST", f"/timesheets/{sid}/submit", token=employee_token)
    if submitted["status"] != "submitted":
        raise RuntimeError("Submission did not succeed")
    if api_json("GET", "/notifications/unread-count", token=manager_token)["count"] != 1:
        raise RuntimeError("Manager notification was not created")
    approved = api_json("POST", f"/approvals/{sid}/approve", token=manager_token)
    if approved["status"] != "approved":
        raise RuntimeError("Approval did not succeed")
    if api_json("GET", "/notifications/unread-count", token=employee_token)["count"] != 1:
        raise RuntimeError("Employee notification was not created")
    summary = api_json("GET", f"/reports/summary?from_week={week}&to_week={week}", token=admin)
    if summary["statuses"]["approved"] != 1 or Decimal(summary["approved_hours"]) != Decimal("7.50"):
        raise RuntimeError("Stored-procedure report disagrees with approval")



if __name__ == "__main__":
    try:
        check_http()
    except Exception as exc:
        # Do not print any response body, token or cookie.
        raise SystemExit(f"HTTP smoke failed ({type(exc).__name__}).") from None
