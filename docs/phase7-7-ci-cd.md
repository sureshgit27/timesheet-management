# Phase 7.7 — GitHub Actions CI/CD

## Scope

This additive overlay enables continuous integration and controlled continuous
delivery for the existing Phase 7.6 repository. It does not change application
models, migrations, dependency manifests, Dockerfiles, credentials, or backup
scripts. The target is GitHub.com with standard GitHub-hosted Linux runners.
No workflow uses a production host, self-hosted runner, real database, SMTP
provider, personal access token or SSH key. No production deployment, remote
repository change, Git push, package publication or Git tag is performed by
applying this overlay.

The release delivery workflow is manually triggered from main, reruns all CI,
and saves the exact five tested Docker images. An optional explicitly selected
job publishes those images to GitHub Container Registry (GHCR); it is disabled
by default. Live deployment remains a separate approved operation after the
production target and operational controls are established.

## 1. Prerequisites and source safety

Finish and commit Phase 7.6 changes; also preserve the Phase 7.5 Docker working
directory and proxy IP (.250) fixes plus the Phase 7.6 corrected Task Scheduler
script. The Git checkout must contain all original Phase 1 configuration files
and real requirements.txt, alembic.ini, package-lock.json and all locally fixed
tests. CI does not patch your tests, database or models to make them pass.

Use your existing working repository (e.g.
E:\AIPro\timesheet-management-publish). Create a branch once previous changes
are committed. Extract the package into that directory (the .github directory
must exist directly at repository root, not under a nested folder).

```powershell
cd E:\AIPro\timesheet-management-publish
git status
git switch -c feature/phase7-7-ci-cd
```

Ensure the Git remote is the intended GitHub repository, not the older local
backup remote:

```powershell
git remote -v
git ls-files .env.docker .env.docker.production .env.docker.production.mail backend/.env frontend/.env
git check-ignore -v .env.docker backend/.env frontend/.env
```

The ls-files command must return no private env files. Do not push if sensitive
files are still tracked; fix the ignore/tracking and review Git history. If an
actual secret was previously committed, removing its file is insufficient:
rotate that credential before sharing the repository, and coordinate safe
history remediation as required. The included path guard detects common
tracked private/generated files in the current checkout; it is not a
content-based secret scanner or history scan. Review the source separately.

Neither SQL dumps, local email files, production settings nor copied data
should enter Git or workflow artifacts. The backup default destination is
outside the repository.

## 2. Run local static checks

```powershell
python deployment/ci/check_repository.py
python -m unittest discover -s deployment/tests -p test_phase77_ci.py -v
```

The workflow structure tests use optional PyYAML. For full local verification
without modifying the backend environment:

```powershell
$toolEnv = Join-Path $env:TEMP "timesheet-ci-tools"
python -m venv $toolEnv
$toolPython = Join-Path $toolEnv "Scripts\python.exe"
& $toolPython -m pip install "PyYAML>=6,<7"
& $toolPython -m unittest discover -s deployment/tests -p test_phase77_ci.py -v
```

The repository checker requires the prerequisite files to be tracked, not
merely present. For any missing Phase 7.5/7.6 source file review your local
Git diff and commit the previous phase first; do not commit environment files.

## 3. Continuous integration

.github/workflows/ci.yml triggers on push to main and feature/**, pull requests
targeting main, and manual dispatch from the Actions UI. It is also callable
from release.yml. It uses read-only contents permissions and pins official
GitHub actions to reviewed full commit SHAs. Checkout does not persist Git
credentials. No pull_request_target event is used.

Job graph:
- Repository and deployment tests: validates tracked files and private ignore
  rules, runs Python unittest deployment and release-verifier suites, checks
  shell syntax.
- Backend regression and Python dependency audit: Python 3.12, existing
  backend requirements plus compatible test tools and the same PyMySQL RSA and
  bcrypt<5 constraints as the Dockerfile. Runs default SQLite/unit pytest
  suite, pip check and pip-audit of the installed backend environment.
- MySQL integration and migrations: a separate disposable MySQL 8.4 service,
  random mapped host port, 127.0.0.1/timesheet_db, CI-only synthetic password.
  Applies the actual Alembic head, validates the 15 required tables, view and
  reporting procedures, runs the 31 database tests and existing API,
  reporting, security, recovery, and notification tests with the appropriate
  RUN_DB_TESTS and RUN_API_DB_TESTS flags. The service account has schema DDL
  permission solely for this disposable migration/test database.
- Frontend: Node 22, npm ci from package-lock.json, ESLint, Vitest, production
  build and npm audit (high or critical gate).
- Docker and backup restore smoke: after all regression jobs succeed, generates
  fresh disposable credentials, parses local and production Compose configs
  (production never started), builds and starts MySQL/migration/API/worker/web,
  verifies readiness and SPA routing, seeds a synthetic admin into the empty
  CI database, logs in via the reverse proxy, creates manager/employee/client/
  project/task, assigns employee as Manager, submits 7.5 hours, approves,
  verifies notifications/reporting, then performs Phase 7.6 backup, verify,
  restore drill and retention preview. The restored counts for users,
  timesheets, entries and notifications must match the synthetic workflow.
  Original CI source stack must still be ready after the isolated restoration.
  Test data, generated env files and SQL dumps are never uploaded.
- CI gate: fails if any prerequisite job failed, was cancelled or skipped.
  This is the single check to require in branch-protection configuration.

Routine CI uploads only synthetic JUnit reports (7-day retention). Dependency
audits are hard gates: fix advisories and dependency compatibility issues
rather than using continue-on-error or skipping tests. Audit databases are
time-dependent, so earlier local success does not guarantee today's scan
will pass. No independent OS-layer/image CVE scanner or full supply-chain
attestation is included; add those before production. The Docker base image
tags and dependency ranges already in the project have not been pinned to
digests or fully locked by this overlay.

The MySQL service configuration is separate from your local or production
MySQL. The Docker smoke script refuses to run outside a GitHub-hosted Actions
runner, or if it sees existing Docker credential files. Do not remove that
guard or run smoke.sh on your workstation. Docker cleanup stops the CI stack;
GitHub discards the hosted runner and its volumes after the run.

## 4. Commit and push CI configuration

```powershell
git add .github deployment/ci deployment/tests/test_phase77_ci.py docs/phase7-7-ci-cd.md
git diff --cached --stat
git diff --cached --check
git status --short
git commit -m "Phase 7.7: CI verification and controlled container release delivery"
```

Confirm that origin is the expected GitHub repository before explicitly pushing:

```powershell
git push -u origin feature/phase7-7-ci-cd
```

If GitHub rejects a push because of remote changes/permissions, fetch and
review the histories; do not force push or rewrite history automatically.
GitHub Actions must be enabled in the repository. A push to the feature
branch runs CI; open Actions in your repository and select Timesheet CI.
Wait for all jobs, including CI gate, to become green. The first run can
take several minutes, especially Docker images, audits and restore drill.
Use GitHub's detailed failed step logs to troubleshoot. Never print real
.env, unredacted compose config, or production secrets. These runs use
synthetic credentials/data only.

Review and merge via a pull request into main after CI passes. If your plan/
repository supports branch protection/rulesets, require PR review and the
CI gate status check on main, block force pushes and limit bypass access.
Do not require a skipped optional registry publication job.

## 5. Controlled release delivery

Once both workflows are available on main, in GitHub Actions choose
**Timesheet Release Delivery** > **Run workflow**:
- Branch: main
- Version: a valid label such as v1.2.0. This is release metadata, not a Git tag.
- Publish registry: leave unchecked on the first run.

Run workflow. The job validates the branch and version, calls the full CI
workflow, then packages the exact tested images from the running smoke-test
containers. The artifact timesheet-images-<commit> contains only images.tar.gz
(image layers/config, no containers/database volumes) and manifest.json
(version, commit, SHA-256, image IDs and tags). The bundle is available
for 7 days; download it if needed. It can be large. No latest tag, new Git tag,
GitHub Release, deployment or production config is created automatically.

A manually approved deployment may load the archive into an appropriate
Docker environment after independently establishing its trusted source and
validating SHA-256; inspect manifest image IDs. Do not load arbitrary
untrusted image archives. The per-image tags in the artifact are
timesheet-ci-<service>:<commit>. The existing Compose deployment builds locally
by default. A reviewed deployment-specific image override, private-registry
pull permissions, compatible migration strategy, backups and rollback runbook
are needed to switch that deployment to published release images.

### Optional registry delivery

Only when ready, configure a GitHub environment named package-release and
restrict deployments to main; use required reviewers if your repository
plan supports them. GitHub's default environment without configured rules
does not automatically provide approval. Review repository/organization
package permissions and storage/billing. Select Publish registry when
manually triggering the release workflow.

The optional job gets packages: write; CI has no such permission, no PAT
and no production secrets are passed. The job downloads the artifact from
the same run, verifies SHA-256, version, source commit and all loaded image
IDs, then authenticates using the run's GITHUB_TOKEN. It publishes the exact
tested five service images as:

```text
ghcr.io/<owner>/<repository>/db:sha-<commit>
ghcr.io/<owner>/<repository>/migrate:sha-<commit>
ghcr.io/<owner>/<repository>/api:sha-<commit>
ghcr.io/<owner>/<repository>/worker:sha-<commit>
ghcr.io/<owner>/<repository>/web:sha-<commit>
```

Registry tags can be moved. Use the reported repo@sha256 digest references in
a later reviewed deployment; they identify the pushed content. Do not assume
the release label creates an immutable registry tag. A registry failure can
leave some packages already pushed; review state and rerun deliberately.
Package visibility is not changed by this workflow. Existing public packages
or organization policies require an independent visibility review. Package
storage and workflow minutes/artifact storage may count against your plan.

No production deployment happens when a registry push succeeds. A true
automatic deployment needs an explicitly approved destination, access model,
migration and rollback procedure, secret storage, monitoring and acceptance
tests; that remains outside this phase.

## 6. Dependabot

.github/dependabot.yml schedules weekly update PRs for GitHub Actions, Python
requirements, npm and Docker base images. Review updates and CI results before
merging. No auto-merge, version bump, production deploy or permission changes
are enabled. GitHub may disable Dependabot according to organization policy.

## 7. Completion checks

- [ ] Prior phases committed; no credentials/dumps in staged files.
- [ ] Phase 7.7 static tests pass (31 checks with PyYAML installed).
- [ ] Feature branch push triggers CI on GitHub.
- [ ] Repository/deployment and backend regression/audit pass.
- [ ] MySQL migration, table/procedure and integration tests pass.
- [ ] Frontend tests, lint, build and audit pass.
- [ ] Docker workflow creates/approves synthetic timesheet and restores backup.
- [ ] CI gate green; review and merge PR.
- [ ] Manual release from main with registry disabled creates verified image artifact.
- [ ] Optional package publication tested only when explicitly selected and approved.
- [ ] No live credentials or production deployment used.

Verification at packaging: 31 new automated tests passed; both workflow YAMLs
parsed, bash run blocks passed bash -n, Python modules compiled. No actionlint,
Docker/MySQL server, actual full user's Windows Git checkout, GitHub runner or
GHCR write session was available here. GitHub must execute the real workflow
to establish CI and release delivery success.
