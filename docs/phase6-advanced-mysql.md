# Phase 6 — Advanced MySQL & reporting optimization

Upgrade candidate for v1.1.0. Keep the completed v1.0.0 tag and existing data. This overlay is based on the archived Phase 2/3/5 source, not a fresh clone of your current Windows files. Review customized source diffs before applying.

## What changes

| New object | Purpose |
|---|---|
| sp_ts_report_summary | Same status counts, total hours, billable hours and approved hours as the Phase 5 dashboard |
| sp_ts_approved_csv | Read approved, scoped export rows using the view; PyMySQL returns rows to FastAPI, which retains CSV escaping and response headers |
| sp_ts_project_hours | Project-level total, billable, non-billable and approved logged hours |
| vw_ts_approved_entries | Approved-only entry joins, using existing recorded billing snapshots |
| ix_timesheets_week_status | Date-first access path for reporting windows |
| ix_timesheets_approver_week_status | Manager and date-range access path |

The new endpoint GET /api/v1/reports/projects accepts from_week and to_week. Both must be Mondays, inclusive, at most 53 weeks, just like the existing endpoints. It returns from_week, to_week and items (project ID, code, name, total, billable, non-billable and approved hours). Only projects containing visible entries are returned. Maximum 2,000 rows, otherwise HTTP 413. This is hours aggregation, not available-capacity utilization or revenue. Existing /reports/summary and /reports/approved.csv retain their contracts, including the CSV 10,000-entry cap and formula-injection protection. No frontend files change.

RBAC stays consistent: Admin all sheets; employee own sheets; manager only sheets where the manager is recorded as approver, including historical approvals. A manager does not gain access to an unsubmitted draft merely by managing the employee/project. MySQL procedures recheck the active actor's stored role and date range, use fixed SQL and INVOKER security, and perform only reads. The application passes the authenticated actor ID; never expose caller-selected IDs as API parameters. These routines do not create database-level per-person isolation from somebody who already has the shared application DB password.

The MySQL path uses bound CALL parameters on the existing SQLAlchemy session connection and drains result sets. SQLite remains an explicit path for the existing isolated ORM test fixtures; a MySQL procedure failure returns an error and never silently falls back to ORM reporting. Approval writes, authentication, refresh rotation and CRUD remain in Python.

Stored function: optional deterministic fn_ts_weekly_overtime in backend/database/phase6_optional_function.sql. It is separate from release migration because MySQL binary logging can add administrator privilege requirements for stored functions. No global settings changes. Triggers are intentionally omitted: adding overlapping workflow logic to triggers could conflict with the existing transactional service and audit design.

## Install on Windows

1. Stop the backend and frontend. Back up the database in MySQL Workbench (Data Export, schema and data, outside Git) and back up current code. If Git is initialized, review working changes, preserve the v1.0.0 release and use a feature branch:

```powershell
cd E:\AIPro\timesheet-management
git status --short
git switch -c feature/phase6-advanced-mysql
```

If the branch already exists, switch to it instead. Do not overwrite uncommitted customizations. Optional: before installing, run the representative benchmark script in Workbench on current data to record a baseline plan.

2. Extract in the project ROOT, not inside backend:

```powershell
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase6.zip" -DestinationPath . -Force
cd backend
.\.venv\Scripts\Activate.ps1
python -m alembic current
python -m alembic heads
```

Before upgrade, current should be 0001_timesheet_schema, and heads should show 0002_advanced_reporting. If current is different, stop and inspect migration history.

3. Grant the extra **local development** privileges needed by the new database object types. Phase 2 granted table DDL but not CREATE ROUTINE/CREATE VIEW. The helper connects using the existing application configuration, identifies the exact authenticated MySQL host account, prompts for DBA credentials and confirmation, and grants only CREATE ROUTINE, ALTER ROUTINE, EXECUTE, CREATE VIEW, SHOW VIEW on timesheet_db. It does not reset a password or create a database. If you have changed the development configuration intentionally, ask the DBA to grant only the necessary schema privileges manually to the exact account. Do not grant ALL PRIVILEGES or global SUPER.

```powershell
python -m scripts.grant_phase6_privileges
```

4. Run the migration against the existing local database and inspect the new revision.

```powershell
python -m alembic upgrade head
python -m alembic current
```

Expected: 0002_advanced_reporting (head). Alembic creates only the two indexes, one view and three procedures. It does not INSERT, UPDATE, DELETE or recreate the 11 existing tables. MySQL DDL implicitly commits, so migration operations are not one atomic transaction. Use a backup and a maintenance window. The migration preflights for existing object names and attempts to clean up only objects created during a failed upgrade. If it fails or detects partially created objects, stop and share the redacted error plus current revision; do not use alembic stamp head or drop arbitrary objects.

## Verify in MySQL Workbench

Connect to 127.0.0.1:3306 and refresh Schemas. Expand timesheet_db > Stored Procedures, Views, and Tables > timesheets > Indexes.

```sql
USE timesheet_db;
SHOW PROCEDURE STATUS WHERE Db = 'timesheet_db';
SHOW FULL TABLES WHERE Table_type = 'VIEW';
SHOW INDEX FROM timesheets;
SHOW CREATE PROCEDURE sp_ts_report_summary;
SELECT version_num FROM alembic_version;
```

Use an existing active application user's ID to test. If there are no users and no admin, create your initial admin via the existing script (interactive, password not echoed):

```powershell
python -m scripts.create_admin
```

Do not create a second admin if one already exists; use the existing admin. Inspect active users:

```sql
SELECT id, full_name, role FROM users WHERE is_active = 1;
SET @actor_id = (SELECT MIN(id) FROM users WHERE role = 'admin' AND is_active = 1);
SET @week = DATE_SUB(CURRENT_DATE, INTERVAL WEEKDAY(CURRENT_DATE) DAY);
CALL sp_ts_report_summary(@actor_id, @week, @week);
CALL sp_ts_approved_csv(@actor_id, @week, @week, 10001);
CALL sp_ts_project_hours(@actor_id, @week, @week, 2001);
```

No result rows is valid for a period with no matching data. If @actor_id is NULL, choose an existing active user (or bootstrap admin first). Compare two employees' own scopes and a manager's assigned submissions using actual test account IDs. Workbench users with database credentials are trusted; do not share those credentials with application employees.

## Tests (Windows local development)

The new Phase 6 unit/API/migration-orchestration set has 21 passing tests and 3 MySQL-only tests skipped when run in SQLite mode in the review environment. The preexisting Phase 2 database, Phase 3 API and Phase 5 reports suites plus Phase 6 are expected to continue passing. Only your local MySQL can confirm actual procedure compilation, privileges, execution and plans.

```powershell
python -m pytest tests/test_phase6_reporting.py tests/test_phase6_migration.py -q
python -m pytest -q
```

Then the real database suites:

```powershell
$env:RUN_DB_TESTS = "1"
python -m pytest tests/test_phase2_database.py -q
Remove-Item Env:RUN_DB_TESTS

$env:RUN_API_DB_TESTS = "1"
python -m pytest tests/test_phase3_api.py tests/test_phase5_reports.py tests/test_phase6_reporting.py -q
Remove-Item Env:RUN_API_DB_TESTS
```

Expected minimums if you have the same earlier suites: combined backend 130 passed (109 + 21), 3 MySQL-specific skips in default mode; MySQL DB 31 passed; API/report suite 85 passed (65 + 20). Counts may differ if extra tests are already present. MySQL integration fixtures are guarded to local MySQL and roll back business rows. Stop other application users before tests; auto-increment gaps are normal. If tests fail, send the first failure rather than changing data/schema or disabling constraints.

## Swagger / UI manual checks

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000/docs. Obtain an access token through the existing login endpoint; authorize with that token in Swagger, then call:
- GET /api/v1/reports/summary
- GET /api/v1/reports/approved.csv
- GET /api/v1/reports/projects

Specify actual Monday date boundaries. The project report should show Decimal hours and no private employee credentials/rate data. Verify non-billable and approved subtotals, empty periods, no access without JWT and no cross-team leakage. Start the existing frontend with npm run dev if desired and visit Dashboard and Reports. Their existing requests should work without UI changes.

## Optimization and stored functions

Open backend/database/phase6_explain.sql in Workbench. Use a real populated date range. Compare EXPLAIN FORMAT=JSON chosen keys/estimated scanned rows before versus after on equivalent data. Observe index read/write tradeoff. Small or empty tables may correctly use full scans. The queries isolate representative predicates; procedure plans with all branches may differ. Do not claim speedup without measuring on realistic data. No indiscriminate OPTIMIZE TABLE, forced indexes, or ANALYZE TABLE operations are included.

Optional: have the DBA review backend/database/phase6_optional_function.sql and run the CREATE FUNCTION and SELECT check. Expected overtime results: 0.00, 0.00, 2.50, NULL. If privileges/binlog policy prevent creation, leave it optional and unchanged; do not weaken server policy.

## Rollback and release

After backing up and stopping the app, to roll back this upgrade intentionally, restore v1.0.0 application code first (the new MySQL service needs routines), and run from backend with the Phase 6 migration file still present:

```powershell
python -m alembic downgrade 0001_timesheet_schema
```

This removes only the Phase 6 procedures, view and indexes. Do not downgrade to base. If you independently installed the optional function, remove it only if you created that object and no other code uses it.

After all local checks pass, update only the backend APP_VERSION in .env and public .env.example to 1.1.0. In frontend run npm version 1.1.0 --no-git-tag-version --allow-same-version, then rebuild/retest. Review and stage intended files, not secrets/backups/venvs, and commit; use v1.1.0 tag only after release verification. Do not use automatic tagging or push until you choose.

For actual production use a separate DBA/migration principal and least-privilege runtime credentials; the helper is only for the existing local dev database. Routine privileges: https://dev.mysql.com/doc/refman/8.0/en/stored-routines-privileges.html . Composite indexes: https://dev.mysql.com/doc/refman/8.0/en/multiple-column-indexes.html .

## Verification scope

Source review and tests used archived Phase 2/3/5 files and an isolated test configuration. The actual Windows .env was not accessed or copied. The MySQL server is on your machine and unavailable in the review environment. Phase 6 remains in progress until you execute Alembic, the real MySQL integration tests and smoke checks. No production deployment or performance guarantee is claimed.
