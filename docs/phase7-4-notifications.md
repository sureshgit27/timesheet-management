# Phase 7.4 — Notifications and Email Automation

An incremental upgrade for the Phase 7.3 Timesheet Management System. The existing timesheet workflow, authorization, reporting stored procedures, and recovery system are preserved. No dependency or secret/configuration files are included.

## 1. Features

| Workflow action | Recipient | In-app notification | Optional email |
|---|---|---|---|
| Employee submits or resubmits | Assigned reporting manager at submission | Yes | Yes |
| Manager approves | Timesheet employee | Yes | Yes |
| Manager rejects | Timesheet employee | Yes | Yes |

Notifications are tied to the committed approval event and recorded in the same business transaction. Failed actions and rolled-back transactions create no notification. Existing historical approval events are not backfilled. Notifications are personal; administrators cannot use the inbox API to read another account's notices. A prior approver may retain a historic notice, but the timesheet link is subject to the existing access checks.

- Protected notification inbox, unread counter, filters and pagination.
- Mark one or all personal notifications as read.
- Optional persistent email outbox, a separate worker, leases, bounded exponential retries, terminal failure states and explicit manual requeue.
- Email messages contain a generic notification and trusted sign-in/inbox link only; no dates, employee names, hours, projects, comments, passwords or tokens.
- The email queue is mode-isolated: jobs generated in local mode cannot be picked up by an SMTP-mode worker.
- In-app notifications work even when email is disabled. When email is disabled at the time of the workflow event, no email job is enqueued; enabling email later does not generate missing historical jobs.
- This phase covers workflow-triggered notices, not scheduled late-submission reminders, email preferences, MFA or delivery/bounce-provider webhooks. Password recovery retains its separate Phase 7.3 delivery path; reset tokens are not put in the notification queue.

## 2. Apply the overlay

Complete Phase 7.3 verification first. Stop the active development servers and any notification workers. Use the publishing clone (not the private backup) and preserve all local changes before extraction.

PowerShell:

```powershell
Set-Location E:\AIPro\timesheet-management-publish
git status --short
git branch --show-current
```

If there are uncommitted Phase 7.3 changes, review and commit them before creating the new branch. Do not overwrite locally edited application files without merging them. Back up the development database in MySQL Workbench (Data Export) or with your usual backup process.

```powershell
git switch -c feature/phase7-4-notifications
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-phase7-4.zip" -DestinationPath (Get-Location).Path -Force
git status --short
git diff --stat
```

Adjust the ZIP path if your browser put it elsewhere. Do not extract to a nested project folder. The original backend/.env, optional backend/.env.security and backend/.env.recovery, frontend/.env, older migrations and node_modules remain unchanged. Use the same working Python interpreter that successfully ran your Phase 7.3 tests; activation is unnecessary if your terminal already uses that interpreter. Verify with:

```powershell
cd backend
python -c "import sys; print(sys.executable)"
python -m alembic current
```

Before upgrading, current should be 0004_password_recovery (head of Phase 7.3, or no head marker once the new file is present). If not, stop and complete the previous phase. If configuring additional private settings in backend/.env.notifications, first confirm Git ignore:

```powershell
cd E:\AIPro\timesheet-management-publish
git check-ignore -v backend/.env.notifications
if ($LASTEXITCODE -ne 0) {
    Add-Content -LiteralPath .gitignore -Value "/backend/.env.notifications"
}
git check-ignore -v backend/.env.notifications
git ls-files -- backend/.env backend/.env.security backend/.env.recovery backend/.env.notifications frontend/.env
```

The last command must print nothing. Never commit private SMTP credentials, database credentials, email files or JWTs.

## 3. MySQL migration

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
python -m alembic heads
python -m scripts.update_phase74_test_contract
python -m alembic upgrade head
python -m alembic current
```

Expected head: 0005_notifications. The helper adjusts exactly two Phase 2 schema assertions, without overwriting the test file or your MySQL 3819 fix. If it reports that the contract differs, stop and add notifications and notification_email_jobs to the two current-table assertions manually. Keep the Phase 2 initial-revision contract unchanged.

MySQL DDL is not generally transactional. Stop and inspect if migration fails partially; never stamp or blindly rerun the migration. The migration creates only two tables and their indexes/constraints. Existing business records and prior security tables are untouched.

MySQL Workbench:

```sql
USE timesheet_db;
SELECT version_num FROM alembic_version;
SHOW FULL TABLES;
SHOW CREATE TABLE notifications;
SHOW CREATE TABLE notification_email_jobs;
SHOW INDEX FROM notifications;
SHOW INDEX FROM notification_email_jobs;
```

Expected:
- notifications: FK recipient_id -> users, FK approval_event_id -> approval_events, unique recipient/event pair, indexed recipient/read/id, nullable read_at.
- notification_email_jobs: unique notification_id FK, stable unique message key, local/smtp mode, status, attempts, available_at, claim token, sent_at, last_error; index on mode/status/available_at/id; check constraints on status, claim and sent state.
- Both tables are empty immediately after upgrade on an untouched installation. Existing tables and stored reporting procedures are retained.

## 4. Automated verification

Run in the backend directory with your working development Python interpreter. Disable both email transports for the baseline suite; fixtures selectively enable local mode for their isolated tests. Ensure APP_ENV is development/testing.

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
$env:RECOVERY_DELIVERY = "disabled"
$env:NOTIFICATION_DELIVERY = "disabled"

python -m pytest tests/test_phase74_notifications.py -q
python -m pytest -q

$env:RUN_DB_TESTS = "1"
try {
    python -m pytest tests/test_phase2_database.py -q
} finally {
    Remove-Item Env:RUN_DB_TESTS -ErrorAction SilentlyContinue
}

$env:RUN_API_DB_TESTS = "1"
try {
    python -m pytest tests/test_phase3_api.py tests/test_phase5_reports.py tests/test_phase6_reporting.py tests/test_phase72_security.py tests/test_phase73_account.py tests/test_phase74_notifications.py -q
} finally {
    Remove-Item Env:RUN_API_DB_TESTS -ErrorAction SilentlyContinue
    Remove-Item Env:RECOVERY_DELIVERY -ErrorAction SilentlyContinue
    Remove-Item Env:NOTIFICATION_DELIVERY -ErrorAction SilentlyContinue
}
```

New suite: 30 cases (29 default passes + 1 MySQL-only skip). The MySQL-specific concurrency test creates only unique synthetic users, a timesheet, event, notification and email job; tests separate connections claiming that one job only, then removes exactly those records in finally. It never processes unrelated jobs or sends real email. If interrupted, inspect synthetic worker-m-* and worker-e-* accounts before cleanup. Ordinary API integration tests use rollback-only fixtures; worker tests that send simulated email use a disposable SQLite database even when MySQL mode is enabled.

Full backend test count depends on your local Phase 1 tests; the available source archive passed 216 tests with 6 MySQL-only skips. Two dependency deprecation warnings were observed. Do not count the skipped tests as real MySQL verification.

```powershell
Set-Location E:\AIPro\timesheet-management-publish\frontend
npm run lint
npm test
npm run build
```

Expected: 137 frontend tests (122 prior + 15 new), lint and build succeed. No new dependencies are required. Do not run npm ci unnecessarily on Windows; stop processes using node_modules first if installation is required.

## 5. Local workflow test

In-app notices always work. To verify the persistent email queue without real SMTP, set local mode explicitly. Stop the old FastAPI server with Ctrl+C before starting a new one. If port 8000 is occupied, identify the existing listener; do not kill arbitrary processes.

Terminal 1 (API):

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
$env:RECOVERY_DELIVERY = "local"
$env:RECOVERY_PUBLIC_ORIGIN = "http://localhost:5173"
$env:NOTIFICATION_DELIVERY = "local"
$env:NOTIFICATION_PUBLIC_ORIGIN = "http://localhost:5173"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Terminal 2 (React):

```powershell
Set-Location E:\AIPro\timesheet-management-publish\frontend
npm run dev -- --port 5173 --strictPort
```

Visit http://localhost:5173. Use a test employee and assigned manager, ideally separate browser profiles so their sessions don't replace one another. Submit a new timesheet containing valid assigned project/task entries; do not use a previously approved week. Manager should see a notice and unread badge (polls up to every 30 seconds when visible). Click Notifications, View timesheet, and Mark as read. Approve or reject from the existing approval workflow. Verify the employee receives a notice, including after resubmission. Use Refresh for an immediate list reload. Mark all as read and verify the count.

Before starting the email worker, inspect database rows:

```sql
USE timesheet_db;
SELECT id, recipient_id, approval_event_id, read_at, created_at
FROM notifications
ORDER BY id DESC
LIMIT 20;

SELECT id, notification_id, delivery_mode, status, attempts, available_at, sent_at, last_error
FROM notification_email_jobs
ORDER BY id DESC
LIMIT 20;
```

Expected local jobs queued with attempts=0. A workflow action must not wait for email delivery.

Terminal 3 (worker): process due local jobs once and then inspect status. PowerShell environment settings are per terminal, so set the mode here too.

```powershell
Set-Location E:\AIPro\timesheet-management-publish\backend
$env:NOTIFICATION_DELIVERY = "local"
$env:NOTIFICATION_PUBLIC_ORIGIN = "http://localhost:5173"

python -m scripts.notification_worker
python -m scripts.notification_worker --once
python -m scripts.notification_worker

explorer "$HOME\.timesheet-notification-outbox"
```

The command without options is read-only. After --once, successfully processed jobs have status sent, sent_at set, and attempts=1. One stable .eml file per local job appears in the outbox; no real email is sent. Open local mail files privately, as they contain recipient email addresses. For continuous polling during local testing:

```powershell
python -m scripts.notification_worker --run
```

Ctrl+C stops the worker. Restarting it does not reset queued or sent jobs. Delayed retries remain queued until available_at; a crashed worker's processing job becomes eligible after the lease expires. Production requires a process supervisor.

## 6. Notification API

All endpoints require existing bearer authentication. No user/recipient ID can be supplied to retrieve other users' notifications.

| Method | Path (relative to /api/v1) | Result |
|---|---|---|
| GET | /notifications?page=1&page_size=20&unread_only=false | Page of own notices |
| GET | /notifications/unread-count | count |
| POST | /notifications/{notification_id}/read | 204; repeat is idempotent |
| POST | /notifications/read-all | updated count |

An unowned ID is indistinguishable from a nonexistent notification (404). The API exposes a timesheet ID, workflow action, week, and read/created timestamps, not email job or mail credentials. The referenced timesheet is separately subject to existing authorization.

## 7. Queue lifecycle and maintenance

queued -> processing -> sent
                    -> queued (retry with backoff)
                    -> failed (attempt limit)
                    -> cancelled (inactive recipient)

The default retry budget is 5 attempts, initial backoff 30 seconds, lease 300 seconds. Failed jobs are terminal until an operator explicitly requeues a single ID. The worker acquires a MySQL row-level lock with SKIP LOCKED, commits a lease and attempt count, then resolves the current recipient and performs delivery outside the transaction. Completion requires the same claim token; stale workers cannot overwrite a newer claim. The recipient must be active at address lookup; a concurrent account change during SMTP cannot retract an email already in flight, so email content contains no private workflow detail.

SMTP does not guarantee exactly-once delivery: if accepted mail is followed by a crash or an uncertain provider response, a retry may send a duplicate. The stable Message-ID assists correlation (not guaranteed deduplication); local files use a stable filename. Failed deliveries record a fixed error category, not SMTP details or credentials. Sent means accepted by the configured transport, not proven inbox delivery. In replication deployments, use row-based replication for SKIP LOCKED reads.

Review a failed job using the SQL above, correct the operational issue, then requeue that exact job (only if you accept possible duplicate mail from an uncertain previous attempt):

```powershell
# Replace 123 with the failed job ID observed in Workbench.
python -m scripts.notification_worker --retry-job 123
python -m scripts.notification_worker --once
```

Do not run --retry-job against arbitrary IDs. It refuses nonfailed and other-mode jobs. No automatic bulk deletion is included; preserve notification/approval history under your retention policy. Local job files can be deleted manually after verifying them.

## 8. Production email configuration

The deployment API and separate worker must agree on NOTIFICATION_DELIVERY. Production forbids local delivery. For a real mail deployment use a secret manager/process environment or an ignored backend/.env.notifications.

- NOTIFICATION_DELIVERY=smtp (disabled by default)
- NOTIFICATION_PUBLIC_ORIGIN: exact HTTPS frontend origin; must match SECURITY_PUBLIC_ORIGIN in production.
- NOTIFICATION_SMTP_HOST: actual provider hostname.
- NOTIFICATION_SMTP_PORT: 465 (implicit TLS) or 587 (required STARTTLS)
- NOTIFICATION_SMTP_SENDER: verified sender address.
- NOTIFICATION_SMTP_USERNAME and NOTIFICATION_SMTP_PASSWORD: configure both or neither, according to provider.
- Optional NOTIFICATION_MAX_ATTEMPTS (1–10), NOTIFICATION_LEASE_SECONDS (120–3600), NOTIFICATION_BASE_RETRY_SECONDS (5–600).

Email settings are separate from Phase 7.3 recovery settings. Configure both if both workflows need email. Do not change existing local jobs to SMTP mode. A local event should never later send real mail merely because the worker configuration changed.

Start the worker with --run under a service supervisor and monitor the queue, especially failed jobs. Use your real mail provider for a controlled live delivery test and verify sender/domain authorization, rate limits, bounce handling and operational monitoring before exposing email in production.

## 9. Release checklist

- [ ] Phase 7.3 local verification complete and committed.
- [ ] New branch and private config ignore confirmed.
- [ ] Migration 0005_notifications at head.
- [ ] Both new tables, indexes and previous reporting routines verified.
- [ ] Combined backend tests pass.
- [ ] Local MySQL DB tests pass.
- [ ] Local MySQL API and concurrency test pass.
- [ ] 137 frontend tests, lint and build pass.
- [ ] Submission notice delivered only to assigned manager.
- [ ] Decision notice delivered only to employee.
- [ ] Read and unread count updates verified.
- [ ] Local email queued, worker consumed it and .eml checked.
- [ ] Delivery retries, isolation and operational status verified.
- [ ] Git diff reviewed; no secrets or local email files tracked.

No automatic push, publication, tag changes or SMTP delivery is performed by this overlay.

## 10. Rollback

Stop all workers and the API before coordinated rollback. Back up data, decide how to preserve queued and sent notification history, and retain the 0005 migration file until downgrade completes. If required, downgrade only to 0004_password_recovery, then restore the Phase 7.3 application version. This drops the two notification tables and their data; it does not undo approval or timesheet decisions, change passwords or revert sent email. Do not downgrade to base.
