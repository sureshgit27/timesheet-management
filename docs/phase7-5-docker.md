# Phase 7.5 — Docker containerization and deployable single-host stack

## Scope and prerequisites

This is an additive source overlay for the existing Phase 7.4 project. It does not modify business logic, database models, migrations, or the original Windows environment files. The existing repository must already contain backend/requirements.txt, backend/alembic.ini, backend/app/core/config.py, all migrations through 0005_notifications, and frontend/package-lock.json. Run from the repository root. Make sure Phase 7.4 and the manager's direct-report assignment workflow are working before testing deployment.

Use Docker Desktop with Linux containers on Windows, Docker Compose v2.24.4 or newer, Git, and Python 3.10+ on the host. Internet access to image/package registries is needed for the first build. The stack uses Python 3.12, Node 22, MySQL 8.4, and Caddy 2.10 image tags. Images are not digest-pinned; scan and pin vetted images before production. The Python build installs the application's existing requirements plus PyMySQL's RSA extra (for MySQL authentication) and bcrypt<5 (for existing Passlib compatibility). Incompatible pins fail the build rather than silently replacing them. The official MySQL initialization scripts run only when the MySQL data directory is new.

Docker Desktop is not required by the existing native Windows installation. The lab uses an isolated MySQL volume, distinct credentials, and a loopback-only web endpoint (localhost:8080). It does not connect to the Windows service on port 3306 or share your local database. No data import or copy is performed. Initial users and projects must be created in the lab.

## 1. Apply the overlay

Use the actual working checkout (for example E:\AIPro\timesheet-management-publish), not a duplicate project. Review Git status and commit or back up completed Phase 7.4 changes before creating a new branch. Extract the zip contents directly into the repository root. Do not replace existing .env files. Check new-file conflicts if the repository already contains Docker material. These are the only new files in this overlay.

In the root .gitignore, add these entries if they do not exist:

```gitignore
/.env.docker
/.env.docker.production
/.env.docker.production.mail
```

Run:

```powershell
docker version
docker compose version
python --version
git status --short
python deployment/init_env.py --mode local
git check-ignore .env.docker
docker compose --env-file .env.docker -p timesheet-lab config --quiet
```

The credential generator refuses tracked/nonignored paths and existing env files. Keep generated credentials private and backed up securely. Never print unredacted `docker compose config` or `docker inspect` output; they may contain passwords. Windows NTFS permissions must restrict the file to trusted users. The generator requests mode 0600 on POSIX systems. Docker administrators can see container environment variables; this is not a general-purpose secret vault.

If Docker reports a subnet collision, choose an unused private IPv4 /24 with `--proxy-subnet` when generating the environment. If a file already exists, preserve its secrets and carefully edit only the subnet and corresponding .2 proxy address; do not regenerate passwords. Existing volumes retain their initial database passwords. Use the explicit project name and env file together in every command.

## 2. Build and start services (local lab)

```powershell
docker compose --env-file .env.docker -p timesheet-lab up -d --build
docker compose --env-file .env.docker -p timesheet-lab ps -a
docker compose --env-file .env.docker -p timesheet-lab logs migrate
```

Expected after startup: db healthy, migrate exited with code 0, api healthy, worker running, web healthy. If anything fails, inspect only the failing service's logs privately:

```powershell
docker compose --env-file .env.docker -p timesheet-lab logs --tail 60 api
docker compose --env-file .env.docker -p timesheet-lab logs --tail 60 db
docker compose --env-file .env.docker -p timesheet-lab logs --tail 60 worker
```

The database health check executes a real TCP query with the migration account. Compose waits for MySQL and successful one-shot Alembic migrations, then starts API and worker. Both check the actual migration head. The API health probe checks /api/v1/ready via loopback with a matching Host and, for production, a trusted HTTPS scheme. Caddy handles same-origin API traffic and React Router fallback. Only Caddy's exact configured proxy address and API's own loopback can supply forwarded headers. Do not expose the API directly or add untrusted containers to the proxy network.

## 3. Verify database and bootstrap the first admin

```powershell
docker compose --env-file .env.docker -p timesheet-lab exec api python -m scripts.docker_checks runtime
docker compose --env-file .env.docker -p timesheet-lab exec api python -m scripts.create_admin
Invoke-RestMethod http://localhost:8080/api/v1/health
Invoke-RestMethod http://localhost:8080/api/v1/ready
Start-Process "http://localhost:8080"
```

Enter the admin name, email and password interactively; an existing administrator is not overwritten. Use exactly http://localhost:8080, not a different hostname, so origin and CSRF checks match. Public registration is disabled in the lab, as in production. Add test managers/employees via the admin UI.

To check the live DB, open a MySQL console inside the container using the generated app password from .env.docker (enter privately at the prompt; the root and migration passwords are not required):

```powershell
docker compose --env-file .env.docker -p timesheet-lab exec db mysql --protocol=TCP -h db -u timesheet_app -p timesheet_db
```

```sql
SELECT VERSION(), CURRENT_USER(), DATABASE();
SELECT version_num FROM alembic_version;
SHOW FULL TABLES;
SHOW PROCEDURE STATUS WHERE Db = 'timesheet_db';
SHOW GRANTS;
EXIT;
```

Expected: MySQL 8.4, timesheet_app, timesheet_db, current migration head (0005_notifications for Phase 7.4), all tables/approved-entry view and three Phase 6 routines. Runtime grant must contain SELECT, INSERT, UPDATE, DELETE, EXECUTE, SHOW VIEW; it should not contain schema DDL, grant option, or global privileges other than USAGE. The migration account has schema-scoped privileges; root is confined to the MySQL service. No host MySQL port is published. The original Workbench connection on 127.0.0.1:3306 still shows only the original Windows database.

## 4. Workflow smoke test

1. As Admin: create a Manager, Employee, Client, Project and Task; set the Employee's reporting manager and assign the project to that manager.
2. As Manager: open the owned active project and assign the active direct-report employee.
3. As Employee: create a weekly timesheet, add entries, save, submit; verify editing locks.
4. As Manager: verify in-app submission notification, approve or reject with a comment.
5. As Employee: verify decision notification and timesheet history.
6. As Admin: verify summary, per-project hours and approved CSV export; verify access from unauthorized roles is denied.
7. Verify worker queue status and local outbox:

```powershell
docker compose --env-file .env.docker -p timesheet-lab exec worker python -m scripts.notification_worker
docker compose --env-file .env.docker -p timesheet-lab exec worker ls -la /var/lib/timesheet/notifications
```

Local recovery and local notification mode write email files to separate private named volumes, not real email recipients. To verify recovery, request a reset from the login page with a test account, then inspect its local reset mail privately (it contains a sensitive one-time token).

```powershell
docker compose --env-file .env.docker -p timesheet-lab exec api ls -la /var/lib/timesheet/recovery
```

Do not post email contents, reset URLs, or screenshots containing credentials.

## 5. Persistence and upgrades

Stop and start containers (named volumes are retained):

```powershell
docker compose --env-file .env.docker -p timesheet-lab down
docker compose --env-file .env.docker -p timesheet-lab up -d
docker compose --env-file .env.docker -p timesheet-lab ps -a
```

Verify your lab data remains. Never use `down --volumes`, `docker volume prune`, or recreate the credential file to fix a database error. For a real upgrade, take and verify a backup first. Stop web, api and worker; build changed images, recreate and run migration, wait for successful migration, then recreate API, worker and web. Do not run destructive downgrades against real data. MySQL DDL is non-transactional.

## 6. Local automated tests

From the repository root:

```powershell
python -m unittest discover -s deployment/tests -v
```

The environment and health tests use Python's standard library; Git must be installed. Shell initializer tests require POSIX sh and are skipped on native Windows. Static YAML checks require PyYAML (optional; install in a separate tooling venv if desired). Actual Compose parsing is checked independently with `docker compose ... config --quiet`. The full application test suites remain unchanged and should be rerun in the existing development environment before release. Do not mount the real Windows .env inside containers.

## 7. Production configuration (not activated by the lab)

Single Linux host / Docker Compose deployment template. A real public DNS hostname must resolve to the host, TCP 80/443 must be reachable, and UDP 443 is optional for HTTP/3. Use a trusted Docker host, firewall, and restricted SSH. Do not deploy the HTTP lab publicly. The production override replaces the lab port binding and uses Caddy automatic HTTPS. The project name and secret file must be distinct from the lab; Caddy certificates and database persist in separate named volumes.

When your real domain is ready, generate the production environment using its hostname:

```bash
read -r -p "Your real public DNS hostname: " TS_HOST
python3 deployment/init_env.py --mode production --domain "$TS_HOST"
docker compose --env-file .env.docker.production -p timesheet-production -f compose.yaml -f compose.production.yaml config --quiet
```

Verify DNS, firewall, port availability, secrets, backups and security acceptance checks before starting it:

```bash
docker compose --env-file .env.docker.production -p timesheet-production -f compose.yaml -f compose.production.yaml up -d --build
docker compose --env-file .env.docker.production -p timesheet-production -f compose.yaml -f compose.production.yaml ps -a
```

Recovery and notification email delivery are disabled initially. In-app notification works without email. The worker exits successfully when notification email is disabled; that is expected. To enable actual email after provider setup, set the selected TS_DOCKER_RECOVERY_DELIVERY and/or TS_DOCKER_NOTIFICATION_DELIVERY in .env.docker.production to smtp. In the ignored .env.docker.production.mail file configure the actual RECOVERY_SMTP_HOST / PORT / SENDER / USERNAME / PASSWORD and/or NOTIFICATION_SMTP_HOST / PORT / SENDER / USERNAME / PASSWORD keys as required by your provider. Use port 465 or 587; use both username/password or neither. Keep the file private; never include it in Git, logs, or a zip. Recreate API and worker with the production Compose command. Both validate email policy at startup. Do not use local email mode in production.

Confirm TLS certificate and renewal, HTTP-to-HTTPS redirects, HSTS, secure cookies, login/refresh, deep links, CSP, direct API isolation, disabled registration, real role authorization and SMTP (if enabled). This is a single-host configuration, not a high-availability solution; production still requires verified backups and disaster recovery, dependency and image scans, secret-manager integration/rotation, monitoring, resource limits sized to workload and a tested upgrade/rollback procedure. Mail mode and data must never be changed implicitly from lab to real production.

## 8. Release checklist

- [ ] Phase 7.4 complete; manager/direct-report assignment checked.
- [ ] Docker Desktop and Compose v2.24.4+ available.
- [ ] Secrets generated and ignored; existing Windows DB untouched.
- [ ] Compose config parses; images build.
- [ ] DB healthy; migrations finish; runtime account has limited privileges.
- [ ] API ready; web healthy and same-origin login works.
- [ ] Admin bootstrap and full role-based workflow pass.
- [ ] Reports, notifications and local recovery verified.
- [ ] Restart preserves lab data.
- [ ] Application regression tests pass; Git diff reviewed.
- [ ] Production config validates separately (without starting it if domain is not ready).

Package verification: static configuration checks, generator tests, fake-MySQL shell checks and health-probe unit tests. Live Docker builds, real MySQL 8.4 migration execution, actual Caddy validation, and browser smoke tests must be performed on a Docker-capable host. No Docker, Podman or Caddy CLI was available in the packaging environment. No production deployment, DNS/SMTP changes, local database import, or Git push was performed.
