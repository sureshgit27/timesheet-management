# Phase 5 — Core UI Components (v0.5.0)

## Release scope

Apply this overlay to the **completed and verified Phase 4 project**. It contains new and modified frontend modules and an additive backend reporting module. No new dependency, MySQL schema change, migration, reset, seed, credential, database file or environment file is included. Existing Phase 1–4 functionality and JWT endpoints are retained.

- Employee: open or create a Monday-start weekly sheet; choose assigned active projects/tasks; edit decimal daily hours and per-day notes; see row/day/week totals; validate 24 hours/day, 2 decimal places, 500 entries and project date limits; warn above 40 weekly hours without blocking; save, submit, view approval history and correct rejected sheets. Submission requires a saved, nonempty sheet. Submitted/approved sheets lock.
- Manager: scoped pending approval queue with review links, approval or mandatory-comment rejection, recorded approval history, update managed projects and tasks, activate/deactivate direct-report project assignments. Managers cannot change ownership or client, or create projects. A manager's timesheet reports use the existing approver scope, not unrestricted current team access.
- Administrator: create/read/update clients, projects and tasks; create and update user accounts, select roles at creation, assign employees to managers, activate/deactivate eligible records, archive projects, assign employees to projects. Existing account roles/passwords are not changed through these forms because the Phase 3 update API does not expose those operations. Administrator deactivation is restricted by the backend.
- All roles: report dashboard for the current week, date-range report, all-status totals and billable/non-billable ratio, pending/approved/rejected/draft counts, approved-only CSV export in authorized scope. Billing is based on each stored entry snapshot. CSV excludes hourly rates and credentials. Formula-leading user text is neutralized. The export is bounded to 10,000 daily entries and 53 complete weeks; shorten the range if the cap is reached.
- Deactivation/archive are non-destructive. Deactivated projects, tasks and assignments are unavailable for new entry; historical approved records remain intact. Phase 3 enforces dependency and permission checks.

The frontend uses the existing responsive dark design and horizontally scrollable weekly table on small screens. Unsaved grid data is not persisted in browser storage; use Save draft before leaving. The existing Phase 3 replace-entries endpoint is transactional but has last-write-wins semantics for simultaneous edits to the same draft, so use one editor tab per week. The UI warns when leaving via links or reloading but not every possible history navigation.

## 1. Install (Windows PowerShell)

Stop the running dev servers, commit or back up customizations to affected files, and extract from the monorepo root.

```powershell
cd E:\AIPro\timesheet-management
git status --short
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase5.zip" -DestinationPath . -Force
```

The archive overwrites the listed Phase 4 frontend files and backend/app/api/v1/router.py (to mount the report router); no files are removed. Existing backend/core settings, JWT secrets, MySQL credential configuration, frontend/.env and migrations are not included and must remain intact.

## 2. Backend regression and database tests

Use your existing working virtual environment and MySQL service. No pip install or alembic migration is required for Phase 5.

```powershell
cd E:\AIPro\timesheet-management\backend
.\.venv\Scripts\Activate.ps1

Remove-Item Env:RUN_DB_TESTS -ErrorAction SilentlyContinue
Remove-Item Env:RUN_API_DB_TESTS -ErrorAction SilentlyContinue

python -m pytest tests/test_phase5_reports.py -q
python -m pytest -q
```

Expected: 22 Phase 5 backend tests; 109 combined tests if your verified Phase 3 baseline of 87 tests is unchanged. The original Phase 1 files and exact local environment are not in the Phase 2–4 overlays, so the full 109-test count is an expected local result, not a claimed execution here.

Now run the MySQL suites only against your existing migrated **local development** database (never production). Existing fixtures roll back their inserted test data.

```powershell
$env:RUN_DB_TESTS = "1"
python -m pytest tests/test_phase2_database.py -q
Remove-Item Env:RUN_DB_TESTS

$env:RUN_API_DB_TESTS = "1"
python -m pytest tests/test_phase3_api.py tests/test_phase5_reports.py -q
Remove-Item Env:RUN_API_DB_TESTS
```

Expected: 31 database tests and 65 API/report suite tests (43 Phase 3 + 22 Phase 5, including eight pure CSV safety tests). Confirm your existing readiness endpoint still reports connected. Do not run migrations, reset the database, or recreate test accounts unless actually needed.

## 3. Frontend regression

```powershell
cd E:\AIPro\timesheet-management\frontend
npm ci
npm run lint
npm test
npm run build
```

Expected: six Vitest files / 95 tests pass, ESLint passes, production build creates dist/. Node 22.12+ recommended (same as Phase 4). Dependency versions have not changed; package and lockfile versions are 0.5.0.

## 4. Run

Backend terminal:
```powershell
cd E:\AIPro\timesheet-management\backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --port 8000
```

Frontend terminal:
```powershell
cd E:\AIPro\timesheet-management\frontend
npm run dev
```

Open http://localhost:5173 using your Phase 3 accounts. Keep the API's hostname and the frontend's hostname consistent as established in Phase 4. Swagger: http://localhost:8000/docs.

## 5. New REST endpoints

Both are authenticated with the existing JWT access token. Responses are non-cacheable; they use the existing timesheet scope on the server.

| Method | Path | Parameters |
|---|---|---|
| GET | /api/v1/reports/summary | from_week, to_week (ISO Monday dates, inclusive) |
| GET | /api/v1/reports/approved.csv | from_week, to_week (ISO Monday dates, inclusive) |

Summary uses a SQL aggregate over accessible timesheets and entries. Empty drafts count as timesheets with zero hours. Total logged hours include all four statuses; approved hours are separate. Export contains approved daily entries only, with timesheet ID, week, employee ID/name, project code/name, task, work date, hours, billable flag and notes. A header-only CSV is valid for an empty API result; the UI disables export when the report has no approved sheets. HTTP 413 indicates more than 10,000 rows. HTTP 422 indicates invalid week bounds. The last week is included through Sunday.

## 6. Local acceptance checklist

Use disposable test records or designated development accounts. Do not create unnecessary live records.

1. Verify backend regression, 22 report tests and MySQL readiness.
2. Verify the 31 database suite tests and 65 API/report suite tests with the designated local MySQL configuration.
3. Verify frontend npm ci, ESLint, 95 tests and production build.
4. Admin: create and edit a non-production client and project; select an active project manager and client; configure billing and dates.
5. Admin: create a test user/employee or reuse a test employee; set reporting manager. Verify role is immutable on edit and protected routes still enforce RBAC.
6. Admin/Manager: create/edit/deactivate/reactivate an eligible task, assign a test employee, verify manager-only scoped project/team access and deactivation/reactivation. Deactivation is reversible where backend rules allow.
7. Employee: open current Monday week. Opening the same week returns the same sheet, not a duplicate. Only active assigned projects and matching active tasks are listed.
8. Enter decimal hours and daily work notes. Verify row/day/week totals, rejection of invalid precision and totals above 24/day, and permitting exactly 24/day. More than 40/week shows a warning but remains valid.
9. Save draft and reload. Saved hours and notes remain; submission is disabled while there are unsaved changes.
10. Submit. Verify read-only state and disappearance of save controls. Manager's pending queue shows the sheet.
11. Manager: open the review; reject with empty comment (blocked), then supply a valid reason. Employee sees rejected status and comment.
12. Employee: correct, save and resubmit. Manager approves. Approved sheet is locked and review actions disappear. History includes all submission/rejection/approval events.
13. Reports: compare admin, manager and employee scope and date filters. Confirm total, approved, billable/non-billable hours, pending count, and status distribution. Export approved CSV; verify only authorized approved daily rows and correct hours/notes.
14. Verify phone-width navigation and horizontal scrolling of weekly rows without hiding required controls.
15. Recheck login, refresh, logout, database integrity and unchanged existing records. Confirm no accidental settings or migration changes.

## 7. Verification performed during build

- ESLint and Vite production build passed.
- 95 frontend tests in six Vitest files passed: 38 original Phase 4 tests and 57 new Phase 5 tests (28 grid/range validation, 20 component tests, 9 workflow contract tests).
- 99 backend tests passed in the available Phase 2–5 sources: 31 database contracts, 3 readiness tests, 43 Phase 3 API tests and 22 reporting tests. The tests used a disposable SQLite database with required FK/check constraints and real FastAPI/JWT integration. The local build used a disposable test configuration because Phase 1's settings module is not included in the overlay archives; no test configuration is shipped.
- A real headless Chromium browser ran against the React development server and actual FastAPI backend with a disposable SQLite database. Login, weekly entry, save, reload with cookie refresh, submit, mandatory rejection comment, employee correction/resubmission, manager approval, approved CSV download, client creation/deactivation and mobile navigation passed. Desktop/mobile layouts inspected. The user's actual Windows/MySQL instance was not modified or tested remotely. Run the local checklist before completing Phase 5.
- Read-only analytics and export do not require a new migration or dependencies.
- The tests are not a security audit, deployment/load test or production readiness certification. Production rollout still needs HTTPS, secure cookies, deployment monitoring/backups, environment-specific testing and operational review.

## 8. Version control

After all local checks succeed, optionally align your existing backend APP_VERSION and .env.example convention to 0.5.0 (keep secrets out of Git). Review staged changes before committing.

```powershell
cd E:\AIPro\timesheet-management
git status --short
git diff --stat
git add backend/app/api/v1/router.py backend/app/api/v1/endpoints/reports.py backend/app/services/reports.py backend/app/schemas/report.py backend/tests/test_phase5_reports.py frontend docs/phase5-core-ui.md
git diff --cached --stat
git commit -m "Phase 5: weekly timesheets, approvals, management and reports"
git tag -a v0.5.0 -m "Phase 5 - Core UI Components"
```

After Phase 5 acceptance, the five requested implementation phases are complete. Deployment/security hardening and release acceptance are separate optional next activities; do not call this a production deployment until the environment-specific checks pass.
