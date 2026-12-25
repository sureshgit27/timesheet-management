# Timesheet Management — v1.0.0 local release verification

## Scope and baseline

All five implementation phases are complete according to the developer's local results. Phase 5 reported 15 checklist items, 109 combined backend tests, 31 MySQL database tests, 65 API/reporting tests, 95 frontend tests, successful ESLint and successful production build. Do not add together these overlapping test suites.

This is a **local release candidate**, not a certification of production deployment. This kit adds a local verification script and its 15 self-tests, a PowerShell wrapper, and two updated frontend dependency manifests. It does not replace your application source, database, migrations, or environment files.

### Frontend dependency review

The saved Phase 5 lockfile was audited on 25 December 2026:

| npm audit scope | Original findings | Updated findings |
|---|---:|---:|
| Runtime only | 0 | 0 |
| All dependencies | 5 | 0 |

The five original findings were 1 moderate, 2 high and 2 critical dependency findings in development/test tooling, not the runtime audit. Updated Vitest from 3.2.7 to 4.1.12 and jsdom from 26.1.0 to 27.4.0, pinned both in the manifests. Existing runtime dependency versions are unchanged. Lint, 95 frontend tests and production build passed on the updated archived frontend. The audit is a point-in-time advisory check, not proof of absence of all security issues. Rerun it locally.

Use a supported Node.js LTS release matching the updated engines: Node 22.12+ on the 22 release line, or Node 24+ (24 LTS recommended). The package also accepts Node 20.19+ on the 20 line for compatibility; do not select an unsupported release for deployment.

## 1. Install the release kit

Stop the running Vite server with Ctrl+C and close any project processes holding node_modules files. Save your work and check your Git status. If you made local custom changes to either frontend manifest, back them up and merge intentionally rather than overwriting them blindly.

From PowerShell:

```powershell
Set-Location E:\AIPro\timesheet-management
git status --short
Expand-Archive -LiteralPath "$HOME\Downloads\timesheet-release-verification.zip" -DestinationPath . -Force
Set-Location frontend
node -v
npm ci --include=dev
npm audit --include=dev --audit-level=high
npm audit --omit=dev --audit-level=high
```

Run each command only if the preceding command succeeded. Do not run npm audit fix --force. If npm reports EPERM, stop the specific Vite/Node processes using this project and retry npm ci. Preserve package-lock.json. An audit network failure is not a pass.

## 2. Align version numbers

The suggested initial local release version is 1.0.0. In frontend:

```powershell
npm version 1.0.0 --no-git-tag-version --allow-same-version
```

In backend/.env, set APP_VERSION=1.0.0. Update the public version setting in backend/.env.example as well, without exposing real secrets. Keep existing database credentials and JWT keys unchanged. Do not copy .env.example over the working .env.

## 3. Run the full verifier

Ensure MySQL is running and the existing local timesheet_db settings are correct. Start or restart the backend in a separate PowerShell terminal:

```powershell
Set-Location E:\AIPro\timesheet-management\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

From the project root in another terminal, run:

```powershell
Set-Location E:\AIPro\timesheet-management
.\backend\.venv\Scripts\python.exe .\scripts\verify_release.py --full --live --expected-version 1.0.0
```

Equivalent wrapper (if allowed by your existing execution policy):

```powershell
.\scripts\verify-release.ps1 -Full -Live -ExpectedVersion 1.0.0
```

Do not change the PowerShell execution policy just to run this wrapper.

The default mode without --full uses read-only database SELECTs and application probes, plus configuration, Git and built-asset checks. With --full, the verifier reruns the project's existing rollback-only database/API integration tests against the guarded local development database and rebuilds frontend/dist. Ensure no one is concurrently using the test database. The script refuses non-local targets. It does not install dependencies, provision users, change passwords, apply/downgrade migrations, create tables, or commit/tag anything.

Verify that the full run shows the expected minimums:
- Combined backend regression: 109 passed
- MySQL database integration: 31 passed
- MySQL API and reports integration: 65 passed
- Frontend Vitest: 95 passed
- ESLint and production build: passed
- Python installed dependency consistency: passed

The verifier checks database version, foreign keys, the migration revision, required tables and enforced CHECK constraints, data-integrity anomalies, application/database readiness, anonymous access, refresh/CSRF rejection, trusted/untrusted CORS, version consistency and built assets. The expected local DB guard is APP_ENV development/testing, MySQL at 127.0.0.1 and timesheet_db. If your local configuration intentionally differs, review it instead of bypassing the guard.

A fresh redacted evidence report is saved at .release/verification-<UTC timestamp>.json. PASS WITH WARNINGS requires reviewing each warning (for example, a dirty Git worktree prior to committing or debug mode in local development). A FAIL means do not tag until corrected. SKIP is not a new test result; full mode is necessary for fresh regression evidence. Do not share your .env file or raw secret values. To test the verifier itself:

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_verify_release.py -q
```

## 4. Audit Python dependencies independently

The project's actual installed Windows Python requirements were not present in the archived overlays. Verify the installed environment before release. Use an isolated tooling environment; this does not upgrade application dependencies:

```powershell
Set-Location E:\AIPro\timesheet-management
.\backend\.venv\Scripts\python.exe -m venv .audit-venv
.\.audit-venv\Scripts\python.exe -m pip install pip-audit
.\.audit-venv\Scripts\python.exe -m pip_audit --path "$PWD\backend\.venv\Lib\site-packages"
```

Review and remediate reported application dependency vulnerabilities before proceeding. If advisory retrieval fails, treat the audit as incomplete.

## 5. Browser acceptance, database recovery and Git

Using existing test accounts/data or a disposable local test dataset:
- Employee: sign in, enter weekly hours and notes, confirm >24 daily is rejected and >40 weekly is warned, submit, confirm locked.
- Manager: approve an assigned submission, reject one with a required comment, confirm unrelated employees' records are inaccessible.
- Employee: correct a rejected timesheet and resubmit; verify historical statuses.
- Admin: check users, clients/projects/tasks, assignments, dashboard and reports; export approved records to CSV. Confirm excluded records are not exported.
- Verify refresh/logout, direct protected URLs, and responsive layout.
- Create a private MySQL backup (for example, MySQL Workbench Data Export, schema plus data, kept outside Git). Verify recovery into a separate disposable database, never by overwriting the only working database.
- Add .release/ and .audit-venv/ to the root .gitignore if not already ignored. Keep .env, node_modules, .venv, dist, database backups and secrets out of Git.
- Review the entire intended source diff, not just the release kit, and stage only intended tracked-source changes. If you have customized changes to the manifests, review them before staging. Once all verification gates pass:

```powershell
git status --short
git diff --stat
git add frontend/package.json frontend/package-lock.json scripts/verify_release.py scripts/verify-release.ps1 scripts/test_verify_release.py docs/final-release-verification.md
git diff --cached --stat
git diff --cached --check
git tag --list v1.0.0
```

Also stage the reviewed Phase 1–5 source changes, the safe .env.example version update and .gitignore changes if not already committed. Do not stage actual .env files. When the intended changes are staged, the existing tag is absent, and all checks passed:

```powershell
git commit -m "Release v1.0.0 - verified timesheet management"
git tag -a v1.0.0 -m "Timesheet Management v1.0.0 - Local Release"
git status --short
git log -1 --oneline
git tag --list v1.0.0
```

If already committed, verify HEAD contains the intended release files before tagging. Do not overwrite an existing tag. Publishing/pushing is a separate decision.

## 6. Separate public-production readiness gate

Source review of Phase 2–5 archived modules confirmed role/ownership checks, hashed rotating refresh tokens, CSRF checks, transactional approval workflows, daily-hour enforcement, and approved-report restrictions. The review was not a penetration test or a deployment audit.

Before public use:
- Configure TLS, production environment, debug off, secure cookies, explicit trusted CORS and a same-origin production reverse proxy routing /api/v1 to FastAPI. Do not expose MySQL publicly or serve the Vite development server.
- Implement and test login/registration throttling (not present in the reviewed app-level auth code), with sensible per-account/IP controls and monitoring.
- Decide whether public self-registration of active Employee accounts is appropriate for this organization; use an invite or administrator-controlled workflow if it is not.
- Review short access-token lifetime (revoking refresh on logout does not immediately invalidate outstanding access JWTs), password recovery/MFA/account lifecycle, refresh-token cleanup and concurrent draft edits.
- Complete dependency security scans, backup/restore rehearsals, least-privilege DB access review, operational monitoring and a deployment rollback plan.

Reference: https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
npm audit: https://docs.npmjs.com/cli/commands/npm-audit
Python audit: https://pypi.org/project/pip-audit/

## Verification performed for this kit

The archived Phase 2–5 source was reviewed; the updated frontend was linted, tested (95 passing) and built; npm advisory results were checked; the verifier's 15 standard-library self-tests passed. The Windows PowerShell wrapper and the actual local MySQL verification must be executed on your machine. No production readiness certification is implied.
