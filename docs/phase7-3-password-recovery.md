# Phase 7.3 — Password Recovery and Account Management

Incremental upgrade to the verified Phase 7.2 application. Preserve v1.1.0 and the existing dashboard, time entry, approvals and reporting. No dependency upgrades, settings files, data resets, old migrations, or earlier test files are included. The existing Phase 2 test contract is updated surgically by a script.

## 1. Scope

- Optional email-based password recovery with a 256-bit random, expiring, single-use reset token. MySQL stores only the SHA-256 digest; the default expiry is 15 minutes.
- Uniform public acknowledgement for active, inactive and unknown accounts; shared IP/account rate limits. A minimum response-time floor mitigates simple timing differences but does not guarantee identical timing under every load condition.
- Recovery links use a fixed configured origin and the URL fragment; React removes the fragment from the current history entry and retains the token only in memory.
- Authenticated self-service profile-name editing, current-password verification before password changes, and sign-out-all-devices.
- Password reset, password change, sign-out-all, administrative email change, or deactivation increments the account's auth version and revokes refresh sessions and recovery tokens. Existing access tokens are rejected on subsequent requests. Already-in-flight requests cannot be retroactively cancelled.
- Existing signed legacy tokens without a version claim are accepted as version zero only. No automatic login after recovery.
- Password-change notification via the selected delivery transport, without sending a password.
- Local private mail outbox (development only); verified TLS SMTP transport for deployment. Recovery is disabled by default until configured.
- Rate-limit and reset-token cleanup scripts are opt-in and bounded. There is no automatic deletion of timesheets or accounts.

## 2. Install (Windows PowerShell)

Use the publishing clone, not the original private backup. Stop the dev servers; review and preserve any existing uncommitted modifications first. Do not overwrite a locally edited application file without merging its changes. Back up the local MySQL schema/data with MySQL Workbench Data Export or your established backup procedure before applying the migration.

```powershell
Set-Location E:\AIPro\timesheet-management-publish
git status --short
git branch --show-current
```

If Phase 7.2 work remains uncommitted, review and commit that phase before starting a new branch. The following assumes the working tree is clean and the ZIP is in Downloads; adjust the ZIP path if your browser saved it elsewhere.

```powershell
git switch -c feature/phase7-3-account-recovery
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase7-3.zip" -DestinationPath (Get-Location).Path -Force
git status --short
git diff --stat
```

Do not copy the package into a nested folder. Preserve backend/.env, backend/.env.security, frontend/.env, existing venv, and package-lock.json. No npm ci or pip install is required if Phase 7.2 dependencies are already installed.

If configuring a separate backend/.env.recovery, confirm it is ignored first:

```powershell
git check-ignore -v backend/.env.recovery
if ($LASTEXITCODE -ne 0) {
    Add-Content -LiteralPath .gitignore -Value "/backend/.env.recovery"
}
git check-ignore -v backend/.env.recovery
git ls-files -- backend/.env backend/.env.security backend/.env.recovery frontend/.env
```

The last command must return nothing. Never commit an actual SMTP credential, database password, local email outbox, reset link, or JWT token.

## 3. Migrate MySQL

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
.\.venv\Scripts\Activate.ps1
python -m alembic current
python -m alembic heads
python -m scripts.update_phase73_test_contract
python -m alembic upgrade head
python -m alembic current
```

Before upgrade, current should be 0003_auth_throttle. Heads should list 0004_password_recovery only. After upgrade, current should be 0004_password_recovery (head). MySQL DDL is not generally transactional: if migration fails, stop and examine the actual schema rather than blindly retrying or stamping.

Run in MySQL Workbench:

```sql
USE timesheet_db;
SELECT version_num FROM alembic_version;
SHOW COLUMNS FROM users LIKE 'auth_version';
SHOW CREATE TABLE password_reset_tokens;
SHOW INDEX FROM password_reset_tokens;
SELECT COUNT(*) AS reset_token_count FROM password_reset_tokens;
```

Expected: new table with unique token_hash, indexed user_id and expires_at, FK to users, issued_version, consumed_at and created_at. The users auth_version column defaults to 0 and existing passwords are unchanged. Count is zero for a fresh migration before any recovery request. The existing three report procedures and approved-entry view remain in place.

Do not use SQL to manually set password hashes or reset auth_version. Do not apply the previous migration's DDL a second time.

## 4. Automated verification

Run the test suites with recovery disabled at startup; the new tests enable local delivery in their own isolated fixtures. Do not activate production settings on localhost. Use the existing development .env and local test database.

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
.\.venv\Scripts\Activate.ps1
$env:RECOVERY_DELIVERY = "disabled"
python -m pytest tests/test_phase73_account.py -q
python -m pytest -q

$env:RUN_DB_TESTS = "1"
try {
    python -m pytest tests/test_phase2_database.py -q
} finally {
    Remove-Item Env:RUN_DB_TESTS -ErrorAction SilentlyContinue
}

$env:RUN_API_DB_TESTS = "1"
try {
    python -m pytest tests/test_phase3_api.py tests/test_phase5_reports.py tests/test_phase6_reporting.py tests/test_phase72_security.py tests/test_phase73_account.py -q
} finally {
    Remove-Item Env:RUN_API_DB_TESTS -ErrorAction SilentlyContinue
    Remove-Item Env:RECOVERY_DELIVERY -ErrorAction SilentlyContinue
}
```

Stop and resolve any failure before release. Phase 7.3 adds 34 backend test cases (33 on default SQLite/code tests; one MySQL-only concurrency test). That concurrency test creates one unique synthetic employee, exercises simultaneous use of its reset token on separate committed connections, and removes only that test account and its dependent rows in finally. Use development MySQL only; an interrupted test may require cleanup of a synthetic reset-race-* employee. The older regression tests use rollback-only fixtures.

```powershell
Set-Location E:\AIPro\timesheet-management-publish\frontend
npm run lint
npm test
npm run build
```

Phase 7.3 adds 17 frontend tests; existing 105 + 17 = 122. No need to reinstall node_modules unnecessarily (the previous Windows EPERM lock was caused by a native module in use). If installation is truly required, stop Vite and test-watch processes first.

## 5. Local recovery verification

Start FastAPI in one terminal using local mode only:

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
.\.venv\Scripts\Activate.ps1
$env:RECOVERY_DELIVERY = "local"
$env:RECOVERY_PUBLIC_ORIGIN = "http://localhost:5173"
python -m uvicorn app.main:app --port 8000
```

Start React in another terminal:

```powershell
Set-Location E:\AIPro\timesheet-management-publish\frontend
npm run dev -- --port 5173 --strictPort
```

Visit http://localhost:5173. Test using a disposable employee, never the only admin account. Keep both frontend and API on localhost rather than mixing localhost and 127.0.0.1 for cookie handling.

1. Sign in as the test employee, visit My account, edit its full name and verify the sidebar updates.
2. Change the password and verify forced sign-out. The old password fails; the new password succeeds. Check a previous session in a second browser/profile is rejected on its next API request.
3. Sign out and click Forgot password? Enter the same employee email. The screen acknowledges the request without revealing account existence.
4. In a separate PowerShell terminal, open the newest development email privately:

```powershell
$latest = Get-ChildItem "$HOME\.timesheet-reset-outbox" -Filter "*.eml" -File |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($latest) {
    & "E:\AIPro\timesheet-management-publish\backend\.venv\Scripts\python.exe" -c 'from email import policy; from email.parser import BytesParser; from pathlib import Path; import sys; print(BytesParser(policy=policy.default).parsebytes(Path(sys.argv[1]).read_bytes()).get_content())' $latest.FullName
}
```

Copy the link privately to your browser; do not paste it into chat, logs, screenshots, or Git. The email body is decoded because MIME may split long lines. The output files contain real reset links; Windows inherits the private home-directory ACL and POSIX uses restricted permissions. Do not use a shared outbox. Delete individual development email files after testing.

5. Enter the new password twice, submit, and sign in normally. Confirm the same link no longer works (reopen it from the email). Verify the original password and other sessions are rejected.
6. Repeat a request with a nonexistent email and compare the acknowledgement; no email should be created for that address.
7. In My account choose Sign out all devices, confirm, and verify another browser session cannot make further authenticated requests.

A reset link is not consumed merely by opening it. A successful reset consumes all outstanding links for the account. If the reset screen reloads after the fragment is removed, reopen the original email link.

## 6. API contract

All paths are relative to /api/v1 and the existing JWT/CORS/Origin rules apply.

| Method | Path | Authorization | Success |
|---|---|---|---|
| GET | /auth/recovery-policy | Public | 200, recovery_enabled |
| POST | /auth/forgot-password | Public; IP/email throttle | 202 generic acknowledgement |
| POST | /auth/reset-password | Valid reset token; IP throttle | 204; cookies cleared |
| GET | /auth/me | Bearer JWT | 200 profile |
| PATCH | /auth/me | Bearer JWT; own name only | 200 updated profile |
| POST | /auth/change-password | Bearer JWT; current password; throttled | 204; all old sessions revoked |
| POST | /auth/logout-all | Bearer JWT | 204; all old sessions revoked |

Payloads: forgot uses email; reset uses token and new_password; change uses current_password and new_password; profile uses full_name. Extra fields such as role and auth_version are rejected. Existing account creation, roles, administrative email edits, and deactivation remain under their current server-side RBAC restrictions.

## 7. SMTP deployment (not required for local verification)

Set the RECOVERY_* settings in the deployment's secret manager/process environment, or in an ignored backend/.env.recovery file. Do not add them to the original .env. Set RECOVERY_DELIVERY=smtp only after a real SMTP service and verified sender are configured. Required values:

- RECOVERY_PUBLIC_ORIGIN: the exact deployed HTTPS frontend origin, identical to SECURITY_PUBLIC_ORIGIN.
- RECOVERY_SMTP_HOST: your mail provider's actual server.
- RECOVERY_SMTP_PORT: 587 for mandatory STARTTLS or 465 for implicit TLS.
- RECOVERY_SMTP_SENDER: verified sender email address.
- RECOVERY_SMTP_USERNAME and RECOVERY_SMTP_PASSWORD: provider credentials if required, both together.
- RECOVERY_EXPIRES_MINUTES: 15 by default (allowed 5–60).

No local file delivery is allowed in production. TLS certificate and hostname verification are mandatory. FastAPI sends email as a best-effort background task after database commit; this is not a durable queue. SMTP failures are logged generically; the user may have to request a new link. A live delivery test, email bounce monitoring, operational queue/retry decisions, and MFA (especially for administrators) remain deployment improvements. In disabled mode password changes still work, but email notifications are not sent.

## 8. Maintenance and rollback

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
.\.venv\Scripts\Activate.ps1
python -m scripts.purge_expired_reset_tokens
python -m scripts.purge_expired_auth_buckets
```

Both are read-only by default. Append --apply only when you intend to remove expired security rows; keep audit logs under your retention policy. Local messages containing links are sensitive, even if the link has expired.

Do not downgrade live security without a coordinated recovery plan. Removing auth_version could make old still-valid version-zero JWTs acceptable again to old code. If rollback is unavoidable, take a backup, stop application traffic, revoke refresh tokens and rotate the signing secret in a controlled deployment before restoring the Phase 7.2 application. Downgrade only to 0003_auth_throttle, not base, and do not delete the new migration file until the downgrade completes. Password changes already committed are not reverted by schema rollback.

## 9. Completion checklist

- [ ] Phase 7.2 changes preserved; new branch created.
- [ ] Local settings and SMTP credentials remain ignored.
- [ ] 0004_password_recovery (head) and schema verified.
- [ ] Combined backend regression suite passes.
- [ ] Local MySQL database tests pass.
- [ ] Local MySQL API/report/security/account tests pass, including concurrent reset.
- [ ] 122 frontend tests, lint, and production build pass.
- [ ] Forgot-password acknowledgement and development outbox verified.
- [ ] New password works and reset link cannot be reused.
- [ ] Old access and refresh sessions are invalidated.
- [ ] Profile updates and role/email protection verified.
- [ ] Change password and sign-out-all verified.
- [ ] Git reviewed; no secrets in tracked files.

No automatic push, tag replacement, application restart or deployment is included. Commit only after local verification and keep the public v1.1.0 tag unchanged.
