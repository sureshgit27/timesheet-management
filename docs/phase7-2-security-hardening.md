# Phase 7.2 — Production security hardening (development candidate)

Preserve published v1.1.0. Apply this overlay to the sanitized local Git repository at E:\AIPro\timesheet-management-publish, not the old backup. No secret/config file, dependency manifest, database rows, or prior migration is overwritten by the package. Existing application authentication, role checks, stored procedures and approval workflows are retained. The new release version can be selected after the broader Phase 7 verification; do not move or reuse the published v1.1.0 tag.

## Security changes

- New migration 0003_auth_throttle (after 0002_advanced_reporting) adds one table, auth_rate_limits, and its expiry index. Existing eleven tables, approved-entry view and three procedures remain unchanged.
- Shared database-backed rate limiter: per-account and per-IP login quotas, registration quota, and refresh quota; atomic upsert + locking read on MySQL, explicit SQLite upsert for isolated tests. Counters persist before credentials are checked, including failed logins. HTTP 429 returns Retry-After and generic text. No raw emails, IPs, passwords or tokens are stored in the bucket table. HMAC keys are domain-separated and window-scoped, using the existing JWT secret. All workers must use the same settings and synchronized clocks. A secret rotation resets rate-limit buckets logically.
- Quotas count validly shaped authentication requests, including successful ones; they are fixed windows, not permanent account locks. Windows can allow bursts around boundaries. Per-account throttling can temporarily affect a victim, and many users behind a NAT may share a quota. Tune based on legitimate traffic. Per-IP protection uses the trusted ASGI peer, groups IPv6 /64, normalizes mapped IPv4, and does not trust request-supplied forwarding headers.
- Production signup always disabled; admins use existing Admin Users management. Development/test registration remains enabled by default, or can be disabled explicitly. A public GET /api/v1/auth/policy communicates only the Boolean registration policy. The UI hides signup and blocks the directly typed signup URL when unavailable or disabled; API enforcement is the real security boundary.
- Production startup rejects debug mode, noncanonical HTTPS origin/CORS, public registration opt-in, short/placeholder JWT secrets, unsupported algorithm, and excessive token lifetimes. Secret checks are heuristic; use a unique cryptographically generated key. No secret is changed by this upgrade.
- Production requires the canonical HTTPS origin even for login/registration/refresh/logout POSTs. Existing refresh rotation, CSRF token checks, Secure/HttpOnly refresh cookie, Secure CSRF cookie and SameSite=Lax remain.
- API denies production HTTP and untrusted Host headers; uses no-store, nosniff, DENY framing, no-referrer, permissions policy, production restrictive CSP and HSTS for HTTPS responses. These API headers do not configure the hosting server's frontend asset headers.
- Production frontend bundle uses /api/v1, deliberately ignoring a developer's configured localhost API address at build time. Serve SPA and API from the same HTTPS origin. Local frontend development still uses its existing VITE_API_BASE_URL or localhost default.
- Bounded cleanup command defaults to a read-only expired-bucket count; --apply removes only expired bucket rows. Schedule it under an appropriate runtime account in deployment. It never deletes user/session/timesheet rows.

This is hardening, not a penetration test or production certification. Not completed here: password recovery/MFA, immediate access-JWT revocation upon logout (existing access TTL remains relevant), reverse proxy TLS setup, edge/global request limits and body-size limits, credential/backup rotation, monitoring, live load testing and deployment. Invalid request bodies and requests rejected before credential handling are inexpensive and are not all counted by the application limiter; configure edge-level controls. Distributed abusive traffic can still create many distinct buckets; monitor and schedule cleanup. Routine/test coverage must be verified on your actual MySQL server.

## 1. Prepare the sanitized Windows working directory

Stop all timesheet frontend/backend servers first. Keep the original private working folder unchanged. Back up MySQL using MySQL Workbench Data Export (schema + data, outside Git). Do not create/reset the database or re-run provisioning just to install the upgrade.

```powershell
cd E:\AIPro\timesheet-management-publish
git status --short
git switch -c feature/phase7-security
```

If branch already exists, switch to it instead. Review local customizations before replacing any overlay files.

The publishing clone normally lacks private environment files and installed dependencies. If not already set up, use the currently working private original's development settings and dependency versions. Confirm .env is ignored **before** copying it:

```powershell
git check-ignore -v backend/.env
if ($LASTEXITCODE -ne 0) { throw "Backend .env is not ignored; stop." }
if (-not (Test-Path backend\.env)) {
    Copy-Item -LiteralPath "E:\AIPro\timesheet-management\backend\.env" -Destination "backend\.env"
}
```

Keep APP_ENV=development, DB_HOST=127.0.0.1, DB_NAME=timesheet_db and existing credentials for local verification. Don't publish or paste .env. If the current publish clone has a working .venv, reuse it. Otherwise build a new venv from the original working Python (never copy a venv):

```powershell
if (-not (Test-Path backend\.venv\Scripts\python.exe)) {
    $sourcePython = "E:\AIPro\timesheet-management\backend\.venv\Scripts\python.exe"
    $versionsFile = Join-Path $env:TEMP "timesheet-v1.1-local-versions.txt"
    & $sourcePython -m pip list --format=freeze | Set-Content -Encoding utf8 $versionsFile
    & $sourcePython -m venv backend\.venv
    & .\backend\.venv\Scripts\python.exe -m pip install -r $versionsFile
}
& .\backend\.venv\Scripts\python.exe -m pip check
```

If these fail, stop; the old working folder is still intact. You can instead install the repository's reviewed requirements files in the new venv, then confirm tests. Frontend .env is not required for localhost default; copy local values only if needed and after checking Git ignore. Install existing locked dependencies if not already installed:

```powershell
cd frontend
npm ci --include=dev
cd ..
```

Stop Vite first if npm raises Windows EPERM. Do not delete the lockfile.

## 2. Install the package and migrate

From the publishing repository root:

```powershell
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase7-2.zip" -DestinationPath . -Force
cd backend
.\.venv\Scripts\Activate.ps1
python -m scripts.update_phase72_test_contract
python -m alembic current
python -m alembic heads
```

Current should be 0002_advanced_reporting; head should be 0003_auth_throttle. The test-contract helper changes only the two Phase 2 ORM/live schema assertions to recognize the new table; the original 0001 migration test remains exact, and your existing CheckConstraint/3819 MySQL fix is preserved. If the helper reports unexpected test content, manually review and update the metadata/schema-table assertions to include auth_rate_limits without changing the base migration test. Never overwrite working local test fixes.

```powershell
python -m alembic upgrade head
python -m alembic current
```

Expected: 0003_auth_throttle (head). MySQL DDL is nontransactional: if migration fails, inspect existing objects and actual revision before retrying. Do not stamp or delete objects blindly.

In Workbench:

```sql
USE timesheet_db;
SHOW TABLES;
SHOW CREATE TABLE auth_rate_limits;
SHOW INDEX FROM auth_rate_limits;
SELECT version_num FROM alembic_version;
```

Expected 12 base tables (11 prior including alembic_version + auth_rate_limits) and the existing approved view. Login will fail closed if the new table has not been created.

## 3. Test with default local policy

Use existing development .env. Do not enable production mode on your HTTP localhost server. Ensure the SECURITY_PUBLIC_REGISTRATION override is absent during the baseline suite (registration enabled by default in dev/test). A separate .env.security file is optional; it is **not** included in this package. Avoid adding these new fields to the original .env because its settings model may reject unknown keys.

```powershell
python -m pytest tests/test_phase72_security.py -q
python -m pytest -q

$env:RUN_DB_TESTS = "1"
python -m pytest tests/test_phase2_database.py -q
Remove-Item Env:RUN_DB_TESTS

$env:RUN_API_DB_TESTS = "1"
python -m pytest tests/test_phase3_api.py tests/test_phase5_reports.py tests/test_phase6_reporting.py tests/test_phase72_security.py -q
Remove-Item Env:RUN_API_DB_TESTS
```

Expected (if the earlier user-confirmed suite is unchanged): Phase 7.2 tests 34 passed/1 skipped, combined backend 164 passed/4 skipped, original MySQL DB 31 passed, MySQL API/report/security 120 passed. Default SQLite mode does not claim MySQL behavior. The explicit MySQL concurrency test uses 12 attempts across four workers and confirms only 3 reservations succeed; it commits only a unique synthetic authentication bucket and deletes that exact key in finally, with a TTL if interrupted. All existing MySQL API fixtures roll back their business test data. Don't run integration suites against production or a concurrently active test DB.

Frontend:

```powershell
cd ..\frontend
npm run lint
npm test
npm run build
npm audit --include=dev --audit-level=high
```

Expected 105 frontend tests passed, lint and build passed. Frontend dependency manifests are not changed. The archived v1.0 release-updated lockfile was audited with zero advisory findings, but rerun your actual local audit. Run Python dependency audit against your actual installed venv using the prior release checklist; no new Python dependency is required.

## 4. Manual security verification

Start Uvicorn from backend in development:

```powershell
cd E:\AIPro\timesheet-management-publish\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

In another terminal:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/auth/policy
curl.exe -s -D - -o NUL http://localhost:8000/api/v1/health
```

Expected registration_enabled=True in ordinary development, no-store and nosniff headers, no HSTS over local HTTP. Use frontend npm run dev to test login and existing dashboards/reports. A production build now routes to /api/v1 on the same host (requires a configured reverse proxy; npm run preview alone is not a production backend proxy).

To verify closed local registration, stop Uvicorn, then in the same terminal:

```powershell
$env:SECURITY_PUBLIC_REGISTRATION = "false"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

GET /api/v1/auth/policy should return registration_enabled=False. The signup link should disappear and directly visiting /register should show registration unavailable. Existing users can still login; admin creates new users. Restart Uvicorn after removing the temporary environment variable to restore normal dev behavior:

```powershell
Remove-Item Env:SECURITY_PUBLIC_REGISTRATION
```

The automated security suite checks throttling with synthetic accounts rather than deliberately locking your actual administrator account. Do not manually clear all throttle rows to bypass a legitimate rate limit.

Optional expired bucket cleanup:

```powershell
python -m scripts.purge_expired_auth_buckets
```

This is read-only. If you authorize deleting expired buckets from your local DB, run:

```powershell
python -m scripts.purge_expired_auth_buckets --apply
```

In deployment schedule a bounded cleanup job with appropriate permissions, synchronized clocks and monitoring. Only expired limiter buckets are deleted. If time synchronization is unhealthy, correct clocks before relying on expiry decisions.

## 5. Future production configuration (do not enable now)

The original backend .env supports existing settings. For the deployment environment only, set APP_ENV=production, DEBUG=false, ACCESS_TOKEN_EXPIRE_MINUTES=15, REFRESH_TOKEN_EXPIRE_DAYS=7, CORS_ORIGINS to the actual canonical same-origin HTTPS frontend origin (or an empty list if the existing config supports it), and a unique high-entropy secret of sufficient length for JWT_ALGORITHM. Use a dedicated least-privilege non-root MySQL account; deployment migration credentials should be separate from runtime credentials. Do not expose MySQL to the public Internet. No real password or token should be committed.

Create backend/.env.security only after git check-ignore confirms it is ignored. For example (replace the host with your actual deployment domain):

```dotenv
SECURITY_PUBLIC_ORIGIN=https://timesheets.example.com
SECURITY_PUBLIC_REGISTRATION=false
SECURITY_LOGIN_ACCOUNT_LIMIT=10
SECURITY_LOGIN_IP_LIMIT=40
SECURITY_LOGIN_WINDOW_SECONDS=900
SECURITY_REGISTER_IP_LIMIT=5
SECURITY_REGISTER_WINDOW_SECONDS=3600
SECURITY_REFRESH_IP_LIMIT=120
SECURITY_REFRESH_WINDOW_SECONDS=60
```

Serve the built SPA and /api/v1 via a common TLS reverse proxy. Keep the backend unreachable from public clients except through that trusted proxy. Configure Uvicorn proxy support only for the actual ingress IP/network (for example, --proxy-headers --forwarded-allow-ips 127.0.0.1 if and only if the ingress is on that loopback and the app is not otherwise reachable). Ingress must replace untrusted forwarded headers, preserve the canonical Host and provide the real external HTTPS scheme. Never use wildcard trust casually. Configure HTTP-to-HTTPS redirect, frontend headers/CSP, request/body limits, global/IP abuse controls, monitoring and TLS renewal at the ingress. Use HTTPS health probes and specify canonical Origin on production auth POST requests from non-browser testing clients.

OWASP references: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html and https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html . SQLAlchemy MySQL upsert: https://docs.sqlalchemy.org/en/20/dialects/mysql.html .

## 6. Review and rollback

Verify current files and .env protections before committing:

```powershell
git status --short
git check-ignore -v backend/.env backend/.env.security
git ls-files -- backend/.env backend/.env.security frontend/.env
```

The last command should return nothing. Stage only reviewed code, migration, tests, docs. Never include generated dependencies, private settings, backups or the original repository's Git objects. Keep the published tag v1.1.0 unchanged. No automatic push or deployment is included.

If this update must be undone, back up and stop the app. Retain the 0003 migration file until downgrade completes, restore the v1.1.0 application source that doesn't need auth_rate_limits, then run `python -m alembic downgrade 0002_advanced_reporting` if deliberately removing the new limiter table. This removes only the new security table/index. Do not downgrade to base. The previously published v1.1.0 repository will not be modified by this overlay.

## Review results and limitations

Based on exactly saved Phase 2–6 overlays and the previously tested release frontend dependency manifests. The current private GitHub/Windows repository and local .env were not accessed. Isolated backend regression tests, SQLite throttle/migration tests, production-style HTTPS TestClient checks and frontend tests were run in a disposable environment. Real MySQL procedure and throttle compilation/concurrency, local environment settings, actual reverse proxy, Python audit and deployment require your own final checks.

Actual isolated archived-source results: 151 backend tests passed, 4 MySQL-only skipped; 34 Phase 7.2 tests passed, 1 MySQL-only skipped; 105 frontend tests passed; ESLint and production build succeeded; lockfile audit returned zero known findings at review time. One pytest dependency deprecation warning was reported.
