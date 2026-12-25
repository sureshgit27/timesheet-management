# Phase 2 — Database design and installation

This additive release builds on the exact Phase 1 project structure:
Windows project path E:\AIPro\timesheet-management, backend settings in
backend/app/core/config.py, and Alembic initialized in backend/alembic.

## Files

- backend/app/db/base.py — declarative metadata, naming conventions, primary key types, timestamps
- backend/app/db/session.py — MySQL engine, connection pooling, UTC sessions, session dependency
- backend/app/models/ — all ten domain models and shared enums
- backend/alembic/env.py — settings-driven migration configuration
- backend/alembic/versions/0001_timesheet_schema.py — immutable initial migration
- backend/scripts/provision_database.py — local development provisioning, reuses .env password
- backend/app/api/v1/router.py — preserves /health and adds /ready
- backend/tests/test_phase2_database.py — model, constraint, migration and integration checks
- backend/tests/test_phase2_readiness.py — readiness response tests

The bundle intentionally excludes existing .env, .env.example, main.py,
requirements, alembic.ini, .venv, Git and frontend files. It replaces the
Phase 1 router.py, alembic/env.py and empty models/__init__.py.

## Relationships

```mermaid
erDiagram
    USERS ||--o{ USERS : supervises
    USERS ||--o{ PROJECTS : manages
    CLIENTS o|--o{ PROJECTS : commissions
    PROJECTS ||--o{ TASKS : contains
    USERS ||--o{ PROJECT_ASSIGNMENTS : receives
    PROJECTS ||--o{ PROJECT_ASSIGNMENTS : has
    USERS ||--o{ TIMESHEETS : owns
    USERS o|--o{ TIMESHEETS : reviews
    TIMESHEETS ||--o{ TIMESHEET_ENTRIES : contains
    TASKS ||--o{ TIMESHEET_ENTRIES : categorizes
    PROJECT_ASSIGNMENTS ||--o{ TIMESHEET_ENTRIES : authorizes
    TIMESHEETS ||--o{ APPROVAL_EVENTS : records
    USERS ||--o{ APPROVAL_EVENTS : performs
    USERS ||--o{ REFRESH_TOKENS : holds
    USERS o|--o{ AUDIT_LOGS : performs
```

The three composite foreign keys on entries establish:
1. The entry's employee is the timesheet owner.
2. The task belongs to the specified project.
3. The employee has an assignment to that project.

Assignment activity, role eligibility and timesheet editability must still
be validated by the service. They are not implied by foreign keys.

## Domain conventions

- Single organization. One reporting manager per employee, and one owning
  manager per project (not necessarily the same person).
- Employees may work on external or internal projects. Internal projects
  may have a null client_id. Project rates assume a single organization currency.
- The service will set approver_id from the employee's manager during
  submission. Admin manages users and projects; manager approves their
  assigned team. The service enforces active manager and employee roles,
  no self-management or self-approval, and authorized changes.
- One timesheet per employee per Monday. day_index 0–6 corresponds to
  Monday–Sunday. The actual date is week_start plus day_index days.
  Zero hours mean no entry; deleting an editable entry clears that day.
- Positive hours are stored as DECIMAL(4,2). At most 24 hours per entry
  enforced by database CHECK; Phase 3 validates daily totals across all
  entries inside a transaction locking the timesheet row. Weekly >40
  is a warning, not a rejection. Phase 3 also validates max two decimal places.
- Entry billable flag and hourly rate are server-controlled snapshots.
  Populate for drafts, update from project rates at submission, freeze when
  submitted/approved. Never use client-supplied snapshots.
- Status flow: draft -> submitted -> approved/rejected; rejected can be
  corrected directly and resubmitted. Submitted and approved are locked.
  On resubmission update submitted_at, clear reviewed_at, and append a new
  submitted event. Old decisions remain in approval_events. ApprovalEvent
  rejects missing or blank-space rejected comments; services additionally
  strip all whitespace, check authorization, and append events atomically.
- Audit and approval history are append-only by application policy, not
  database triggers or privilege enforcement. Do not store passwords,
  raw tokens or sensitive request payloads in audit details.
- Use UTC naive timestamps consistently (connection time_zone '+00:00').
  created_at and updated_at default in DB; ORM updates advance updated_at.
  Raw SQL updates must set updated_at explicitly.
- Avoid hard deletion of historical users, projects, tasks, assignments or
  timesheets. Use is_active or project status instead. Foreign keys RESTRICT,
  including historical approval/entry records. No destructive cascade.
- Access/refresh token logic, password hashing, seed admin account, user
  registration and privilege checks will be implemented in Phase 3.

## Local installation

### 1 — Merge the additive release

From project root in PowerShell (after saving a clean Phase 1 commit):

```powershell
cd E:\AIPro\timesheet-management
git status --short
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase2.zip" -DestinationPath . -Force
git status --short
```

If your download is in another folder, substitute its actual path. Stop if
you have customized the files this bundle replaces; compare and merge before
overwriting. Do not extract into a second nested project folder.

### 2 — Provision and migrate

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip check
python -m scripts.provision_database
python -m alembic upgrade head
python -m alembic current
python -m alembic check
```

Enter your MySQL administrator username and password only in the local
terminal. The script uses your existing backend/.env DB_PASSWORD to create
the app account and gives it only privileges scoped to timesheet_db. It does
not reset an existing account's password. MySQL 8.0.16+ is required.
For production, use separate runtime (DML) and migration (DDL) accounts.

Expected Alembic current revision: 0001_timesheet_schema (head). Do not run
the initial migration on a database containing preexisting application tables.
MySQL DDL is not transactional; on failure stop and inspect the migration
state. Never run downgrade to base unless intentionally deleting all tables.

### 3 — Test

```powershell
python -m pytest tests -v
$env:RUN_DB_TESTS = "1"
python -m pytest tests/test_phase2_database.py -v
Remove-Item Env:RUN_DB_TESTS
```

The default database tests use an isolated SQLite substitute and also compile
MySQL DDL. RUN_DB_TESTS=1 instead runs the data/constraint tests on the
migrated local MySQL database; unique test records are enclosed in transactions
that roll back. The test run can advance auto-increment counters but does not
commit fixture records. Only run against the development database.

Open http://localhost:8000/api/v1/health and http://localhost:8000/api/v1/ready
after starting the backend. /health is a liveness endpoint independent of
the DB. /ready executes a connectivity probe and checks that Alembic has a
recorded revision; it does not check every table or verify the latest head.

### 4 — Review and commit

After successful migration, tests and readiness verification, update
APP_VERSION to 0.2.0 in both backend/.env and backend/.env.example. (The local
.env is ignored by Git.) Re-run the health tests, verify no secrets are staged
and commit the release. Tag v0.2.0 only after success.
