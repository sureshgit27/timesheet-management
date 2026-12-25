# Phase 3 — FastAPI backend release

This is an additive release for the verified Phase 1 and Phase 2 project.
No new database tables, migration, dependencies, .env values or frontend
modifications are required.

## Installation on Windows

1. Stop the running backend (Ctrl+C). Confirm Phase 2 is committed.
2. Download timesheet-phase3.zip. From the project root:

```powershell
cd E:\AIPro\timesheet-management
git status --short
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase3.zip" -DestinationPath . -Force
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip check
python -m alembic current
python -m alembic check
```

The archive replaces app/main.py (adds sanitized error handling and API cache
controls), app/api/v1/router.py (adds endpoint routers), and the previously
empty schemas/services/endpoints package initializers. If you customized
these, compare and merge first. It does not replace config.py, models, db
session, .env, .env.example, Phase 1/2 tests, or the Alembic revision.

Expected revision: 0001_timesheet_schema (head).

## Initial admin setup

```powershell
python -m scripts.create_admin
```

Provide the application administrator's name, email and a new password of
at least 12 characters and no more than 72 UTF-8 bytes. This is not the
MySQL root or timesheet_app password. The password is prompted without echo.
The script stops if any administrator already exists. Run it once, not
concurrently. Subsequent accounts can be created by an administrator.

## Automated verification

```powershell
python -m pytest tests -v
```

Expected: 87 tests (10 Phase 1, 34 Phase 2, 43 Phase 3). Phase 3 uses a fresh
SQLite schema per test and the actual FastAPI routes, JWTs, services and
SQLAlchemy models. The release was also tested against a reconstructed Phase 1
health suite and the actual Phase 2 source archive (with your previously
verified MySQL-specific exception-test correction).

Repeat the live MySQL verification in the development database:

```powershell
$env:RUN_DB_TESTS = "1"
python -m pytest tests/test_phase2_database.py -v
Remove-Item Env:RUN_DB_TESTS

$env:RUN_API_DB_TESTS = "1"
python -m pytest tests/test_phase3_api.py -v
Remove-Item Env:RUN_API_DB_TESTS
```

Expected: 31 Phase 2 and 43 API suite tests in the respective runs. The MySQL API
fixture binds serial requests to a single outer transaction and uses SQLAlchemy
savepoints; fixture records have unique keys, and the outer transaction rolls
back. Do not point this at a production database. It requires the exact local
development configuration, may advance AUTO_INCREMENT counters, and does not
exercise concurrent independent MySQL connections. The actual MySQL API mode
could not be executed in the build environment; run it locally before tagging.

## Start the API

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Swagger: http://localhost:8000/docs
Readiness: http://localhost:8000/api/v1/ready
All business routes below are relative to /api/v1.

## Authentication contract (for React Phase 4)

| Method | Route | Access |
|---|---|---|
| POST | /auth/register | Public, employee only |
| POST | /auth/login | Public |
| POST | /auth/refresh | Refresh cookie + X-CSRF-Token header |
| POST | /auth/logout | Refresh cookie + X-CSRF-Token if cookie exists |
| GET | /auth/me | Valid access bearer token |

Registration and login accept JSON:
```json
{"full_name":"Sample Employee","email":"sample@example.com","password":"Use-your-own-strong-password"}
```
Login uses only email and password. Send true credentials locally rather than
using the example password. Successful login returns access_token, token_type,
expires_in, csrf_token, and user (never password hash). The refresh token is
only in the HttpOnly timesheet_refresh cookie, path /api/v1/auth (respects
API_V1_PREFIX). timesheet_csrf is a readable cookie at path /; send it as
X-CSRF-Token on refresh and logout. Refresh and logout use no JSON body.
Both cookies are host-only, SameSite=Lax; production uses Secure cookies.
Use localhost for both Vite and the API in development, and a same-host HTTPS
reverse proxy for production. Keep access tokens in memory; never put raw
refresh credentials in localStorage. Axios should use withCredentials,
single-flight refresh, and a single retry. On refresh 401, redirect to login.
Access tokens remain valid until expiry after logout; deactivation is checked
on every request. Refresh rotates on each use and renews the configured 7-day
expiry; replaying an already-revoked token revokes the entire token family.
Current active role is always read from the database, never trusted from the
client. No-store headers apply to API responses.

Swagger: log in, copy access_token, click Authorize, and paste the token
without "Bearer ". For refresh/logout, provide csrf_token in X-CSRF-Token;
the same-origin browser sends the HttpOnly cookies. Clear/re-authorize with
a new access token when switching roles.

## Users and catalog

| Method | Route | Access |
|---|---|---|
| GET | /users | Admin all, manager direct reports |
| POST | /users | Admin |
| GET | /users/{id} | Admin, manager direct reports |
| PATCH | /users/{id} | Admin |
| DELETE | /users/{id} | Admin (soft deactivation) |
| GET, POST | /clients | Admin |
| GET, PATCH, DELETE | /clients/{id} | Admin |
| GET | /projects | Admin all, manager owned, employee assigned active |
| POST | /projects | Admin |
| GET | /projects/{id} | Resource scope |
| PATCH, DELETE | /projects/{id} | Admin or owning manager |
| GET, POST | /projects/{id}/tasks | Scope / admin or owning manager |
| GET, PATCH, DELETE | /projects/{id}/tasks/{task_id} | Scope / admin or owning manager |
| GET, POST | /projects/{id}/assignments | Admin or owning manager |
| DELETE | /projects/{id}/assignments/{employee_id} | Admin or owning manager |

"Delete" means soft deactivate or archive. There are no destructive deletes of
historical data. Manager can create assignments for direct reports on owned
projects; administrator may assign across reporting teams. Ownership and
client changes are admin only. The team reporting relationship and project
manager can differ. Employee project data has hourly_rate=null; approved
reporting rates are visible only to authorized manager/admin.

User roles are chosen at account creation and are immutable through this
release. Manager deactivation is blocked if there are active reports,
active/on-hold projects or pending approvals. Administrator deactivation is
intentionally blocked to prevent locking out the installation. Manager
reassignment for employees is supported in PATCH /users/{id}. Account password
recovery, email verification/invites and administrative role-transfer/recovery
procedures require further hardening before public production deployment.

All list responses are:
```json
{"items":[],"total":0,"page":1,"page_size":20}
```

Query parameters: page >=1, page_size 1–100. Users support role/active;
clients active; projects status/search; timesheets status/week_start/employee_id.

## Manual smoke workflow

Use real IDs from API responses (the numbers below are illustrative).

1. Admin login; authorize Swagger.
2. POST /users with manager payload:
   ```json
   {"full_name":"Manager One","email":"manager@example.com","password":"Use-your-own-strong-password","role":"manager"}
   ```
3. POST /users with employee payload, manager_id from step 2:
   ```json
   {"full_name":"Employee One","email":"employee@example.com","password":"Use-a-different-password","role":"employee","manager_id":2}
   ```
4. POST /clients: {"name":"Demo Client"}
5. POST /projects:
   ```json
   {"code":"DEMO-001","name":"Demo Project","client_id":1,"manager_id":2,"is_billable":true,"hourly_rate":"1000.00"}
   ```
6. POST /projects/{project_id}/tasks: {"name":"Development"}
7. POST /projects/{project_id}/assignments: {"employee_id":3}
8. Login as employee, replace Swagger access token.

## Timesheet and approval API

| Method | Route | Access |
|---|---|---|
| GET | /timesheets | Admin global, manager review scope, employee own |
| POST | /timesheets | Employee |
| GET | /timesheets/{id} | Scoped |
| PUT | /timesheets/{id}/entries | Employee owner, editable states |
| POST | /timesheets/{id}/submit | Employee owner, editable states |
| GET | /approvals/pending | Manager, assigned pending |
| POST | /approvals/{id}/approve | Assigned manager |
| POST | /approvals/{id}/reject | Assigned manager |

Employee: POST /timesheets
```json
{"week_start":"2026-12-21"}
```
One per employee per Monday. A duplicate returns 409. No future-week
restriction was specified; entries are still required to be within project
start/end dates when those dates are set.

PUT /timesheets/{id}/entries replaces the entire grid atomically:
```json
{
  "entries": [
    {"project_id":1,"task_id":1,"day_index":0,"hours":"7.50","notes":"Development"},
    {"project_id":1,"task_id":1,"day_index":1,"hours":"8.00","notes":"Testing"}
  ]
}
```
Use actual IDs. day_index 0–6 (Monday–Sunday); omit zero-hour cells, send
{"entries":[]} to clear an editable sheet. Hours are positive Decimal with
two decimal places and aggregate <=24 per day. Over 40 hours weekly results
in weekly_warning=true, not a rejection. Max 500 positive entries per week.
Only active assignments, active projects and active matching tasks qualify.
The employee cannot submit rate snapshots, status or employee_id. API reads
return week_end, daily_totals, total_hours, billable_hours, non_billable_hours,
weekly_warning, entries (details) and approval_events (details); Decimals
serialize as strings. Use numeric conversion for frontend math.

POST /timesheets/{id}/submit with no body. Empty sheets are rejected. The
reporting manager must be active; the responsible manager is snapshotted at
submission. Billable flags and rates are refreshed from project at submit;
submitted/approved records cannot be edited.

Manager: log in, authorize, GET /approvals/pending and inspect detail.
POST /approvals/{id}/reject:
```json
{"comment":"Please correct the work notes."}
```
Employee may replace rejected entries and submit again; the previous decision
remains in approval_events and the current reporting manager is selected
again. POST /approvals/{id}/approve accepts no body or {"comment":"Reviewed"}.
Approved sheets are locked permanently. Manager approval uses the snapshotted
reviewer rather than the reporting relationship changing mid-submission.
Admin cannot approve, in line with the requested role policy.

All mutations use explicit transactions; timesheet mutations acquire row
locks, validate existing records and write approval/audit records in the same
transaction. Project, task and assignment changes lock their rows to
coordinate with timesheet validation. Deadlocks or timeouts return 409
with a retry message, not raw SQL. Scope violations on resource IDs return
404; role violations return 403; invalid/expired access 401. Invalid
requests return 422 and duplicate/state conflicts return 409.

## Release and limitations

After successful real MySQL verification, change APP_VERSION to 0.3.0 in
backend/.env and backend/.env.example, run the regression suite, review
staged files (never stage .env), commit and tag v0.3.0.

This is the backend feature foundation, not yet public-production certified.
Phase 4 connects React. Phase 6 adds dashboard/reporting/CSV. Phase 7 adds
multi-connection concurrency and security tests, rate limits/brute-force
protection, account recovery and public registration controls, token cleanup,
access-token revocation policy, and dependency/security review. Phase 8
adds deployment, HTTPS, database privilege separation and backup/monitoring.
