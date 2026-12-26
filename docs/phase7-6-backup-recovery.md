# Phase 7.6 — Automated MySQL Backup and Disaster Recovery

## Scope and safety

Additive overlay for the Phase 7.5 Docker deployment. This module defaults to
the timesheet-lab Compose project and its MySQL database only. It does NOT
access the separate native Windows MySQL service, publish MySQL ports, alter
database rows, change Alembic revisions, or replace existing application or
Compose files. Use the working checkout, not a second copy of the project.

The backup is a logical MySQL dump of timesheet_db in gzip format. InnoDB
consistent reads use --single-transaction and --quick; tables, views, routines,
triggers and events are included. Do not run migrations, ALTER/DROP/TRUNCATE,
or other concurrent schema operations during an online dump. Table inventories
are checked before and after; this is not a guarantee against every possible
concurrent DDL operation. All data tables must be InnoDB.

The Docker operator already has privileged host/container access. For complete
routine definitions the script uses the existing database container's root
credential internally via a temporary restrictive client option file, never
in Docker command arguments or terminal output. No new DB user or grant is
needed. Root password must be the existing Phase 7.5-generated 64 hex
characters. The backup contains sensitive database content (user details,
password hashes, refresh/reset token hashes, audit records, etc.). Gzip and
SHA-256 are NOT encryption or signatures. Store it on an encrypted,
access-controlled volume and keep a separately secured offsite copy. Verify
the authenticity of backups independently before restoration. Never send
the SQL archive, JWT secret, database passwords, or private outbox mail in chat.

This is a full logical database backup, not binary-log point-in-time recovery,
a physical database snapshot, or replication. It does not back up Windows
MySQL, Caddy certificates, local .eml outboxes, environment files, external
mail-provider state, or Docker images. Those need separate secured retention.
The source contract is deliberately fixed at 0005_notifications; when a
future migration changes the schema, update the backup contract and test a
new restore before relying on it.

## 1. Apply and verify

Confirm the Phase 7.5 working stack is healthy, and that the Docker proxy
working-directory/IP fixes are committed before Phase 7.6. Extract this
overlay directly into the repository root.

```powershell
cd E:\AIPro\timesheet-management-publish

Test-Path deployment\backup\mysql_backup.py
Test-Path deployment\backup\Register-BackupTask.ps1
Test-Path deployment\tests\test_phase76_backup.py
docker compose --env-file .env.docker -p timesheet-lab ps -a

python -m unittest discover -s deployment/tests -p test_phase76_backup.py -v
```

No additional Python dependencies are required. The tests exercise integrity,
atomic publication, retention, streaming, path safety and simulated Docker
restore/cleanup behavior. They do not launch real Docker containers.

All examples below run from the root. The default destination is
%USERPROFILE%\timesheet-backups\timesheet-lab, outside the Git repository.
Choose a private encrypted backup location if appropriate. The script
requires mode 0700 on the per-stack directory on POSIX; on Windows it relies
on the operator setting restrictive NTFS permissions. Review the directory
permissions privately. If the destination is custom, use the same absolute
--backup-dir option for every command (before the action).

## 2. Create and verify a backup

```powershell
python deployment/backup/mysql_backup.py backup
python deployment/backup/mysql_backup.py list
python deployment/backup/mysql_backup.py verify --bundle latest
```

The tool discovers exactly one healthy db container in the selected Compose
project. It records its exact MySQL image ID, server version, migration head,
table/view/routine/trigger/event inventory and UTC timestamp. It streams a
compressed dump into a private temporary directory and checks the compressed
SHA-256, gzip integrity and byte count. Only a successful bundle is renamed
into the completed backup directory; failure removes the temporary staging
folder in normal execution. A forced machine shutdown can leave a
.partial-* folder. Do not use partial folders as backups. Completed files:

```text
timesheet-backups/
  timesheet-lab/
    backup-<UTC timestamp>-<random suffix>/
      database.sql.gz
      manifest.json
    history.log
```

Manifest checksum detects accidental corruption; it is not authentication.
A successful verify result is necessary but does not establish restorability.
No source row count is taken from an inconsistent moment while users are
writing; compare restored row counts with known test data or a separately
coordinated application snapshot instead.

## 3. Run a real isolated restore drill

```powershell
python deployment/backup/mysql_backup.py restore-drill --bundle latest
```

The drill first verifies the archive. It starts a new, randomly named MySQL
container using the exact source database image ID stored in the manifest,
with Docker networking disabled, no published ports, no bind mounts, a
new anonymous MySQL data volume and freshly generated unrelated credentials.
The event scheduler is disabled. It checks a fresh empty database before
streaming SQL, then checks the exact schema inventory, migration revision,
CHECK TABLE results, row counts, representative foreign-key invariants and
the reporting view using the runtime DB account. When an active administrator
exists, all three stored procedures are invoked using a valid small date
range without printing report contents. The script measures elapsed time.
This does not execute the application or email worker, or compare all
possible business-level invariants.

The default drill removes only its own verified labeled container and its
anonymous data volume, never the live timesheet data volume. If cleanup cannot
be verified, the script reports failure and the drill name. Check the
container's label and network before manually removing it. No volume prune is
used. Afterward, verify the original stack is still healthy:

```powershell
docker compose --env-file .env.docker -p timesheet-lab ps -a
Invoke-RestMethod http://localhost:8080/api/v1/ready
```

For a retained recovery staging database:

```powershell
python deployment/backup/mysql_backup.py restore-drill --bundle latest --keep
```

Only successful restores are retained; the container name, exact ID and
targeted cleanup command are displayed. It remains isolated and has a new
database volume; never point a live application at it without reviewing
credential/grant, role, token and mail-queue reconciliation. The tool does
not automatically switch application traffic or restore into a live DB.

## 4. Retention

Default backup has no automatic deletion. Preview retention:

```powershell
python deployment/backup/mysql_backup.py prune --older-than-days 30 --keep-last 7
```

This previews only verified bundles older than 30 days after preserving the
seven newest verified backups. Invalid, incomplete, unknown or extra-file
bundles are preserved. After reviewing the list and confirming the offsite
copy, enable the explicit deletion operation:

```powershell
python deployment/backup/mysql_backup.py prune --older-than-days 30 --keep-last 7 --apply
```

Or combine a new successful backup with retention:

```powershell
python deployment/backup/mysql_backup.py backup --retain-days 30 --keep-last 7
```

No pruning occurs after a failed backup. An operation lock prevents overlapping
operations in the same backup directory. If a crash leaves .operation-lock,
check that no manual or scheduled process is running before removing that
single empty lock directory; do not delete source volumes or existing bundles.

## 5. Windows Task Scheduler

After a successful backup and real restore, register the daily backup for 02:00
in the current Windows user's local timezone:

```powershell
.\deployment\backup\Register-BackupTask.ps1 -At "02:00"
Get-ScheduledTask -TaskName "Timesheet-MySQL-Backup-local"
Start-ScheduledTask -TaskName "Timesheet-MySQL-Backup-local"
```

This uses the absolute paths of the current Python and Docker executables,
even if Docker was added only to the current terminal PATH. It registers a
limited interactive-user task, does not overwrite an existing task, and
ignores overlapping task instances. Keep this repository and installed
executables at their registered paths. The task needs the same user to be
signed in, Docker Desktop running and the source database healthy. If the
computer is off, asleep or signed out, a backup is not guaranteed. Do not
assume a daily task means daily backups occurred. Verify LastTaskResult after
completion and the new bundle/history:

```powershell
Get-ScheduledTaskInfo -TaskName "Timesheet-MySQL-Backup-local"
python deployment/backup/mysql_backup.py list
Get-Content "$HOME\timesheet-backups\timesheet-lab\history.log" -Tail 10
```

Review status without posting credentials or SQL. LastTaskResult 0 and a new
verified bundle indicate successful completion. The history log uses UTC.
Retention is opt-in: when registering the task for the first time, add
-EnableRetention -RetainDays 30 -KeepLast 7 to enable automatic removal as
described above. Do not register another task under the same name. Use Task
Scheduler's UI to disable/edit an existing task. If script execution is
blocked, inspect the supplied script and follow your workstation's approved
execution-policy process for this file; do not disable system-wide policy.

## 6. Disaster recovery runbook

Recovery point objective (RPO): target <=24 hours only for successful daily
backups. Recovery time objective (RTO): measure with a real drill; not yet
established. A schedule alone is not an SLA. Retain multiple verified restore
points, encrypted offsite copies on independent storage, and periodic recovery
tests. Restrict deletion rights and monitor failures and age of last success.
For production consider managed backups/PITR, immutable copies, encryption,
and monitoring on an always-on Linux host with an approved scheduler.

1. Declare the incident; isolate affected systems and stop writes and all
   notification workers before a real cutover. Preserve old data and logs
   read-only where possible. Do not delete the old volume.
2. Confirm the most recent authentic backup taken before the incident. If
   latest is corrupt or too recent, explicitly choose an earlier bundle by
   name; verify the archive and metadata. Restore on a separate trusted host
   or isolated container using the verified archive and compatible retained
   exact database image. The restore-drill --keep option is the safe staging
   operation. Record elapsed recovery time and review row counts, workflow
   and privilege checks.
3. Keep the exact source DB image and application release in secure backup
   storage independently. The backup manifest contains the image ID. If the
   image was lost, the drill refuses to pull or substitute an unverified
   image. Export the source DB image separately while it is running:

```powershell
$cid = docker compose --env-file .env.docker -p timesheet-lab ps -q db
$image = docker inspect --format '{{.Image}}' $cid
$destination = Join-Path $HOME "timesheet-backups\mysql-image.tar"
docker image save --output $destination $image
Get-FileHash $destination -Algorithm SHA256
```

   Preserve the image, trusted hash, source release and private deployment
   configuration in separate access-controlled, encrypted storage. On a new
   trusted host use docker image load --input with the verified image archive
   (not an arbitrary downloaded image).
4. Plan a separate production replacement stack using the reviewed restored
   data, fresh credentials and a known compatible application release.
   A DBA/operator must approve the volume handover or restore into a new
   replacement database, validate runtime privileges/definers and schema,
   rotate JWT/database credentials and invalidate restored refresh/reset
   sessions as appropriate. Test admin, manager, employee, reporting and
   stored procedures. This phase intentionally does not provide a command
   that overwrites an active production database.
5. Keep notification/recovery email disabled during cutover. Database
   recovery can roll back mail-job state but cannot retract delivered SMTP
   mail. Reconcile jobs with provider/audit evidence before reactivating the
   worker. Rotate any compromised secrets; recover certificate state and
   other independent assets as needed. Confirm incident-specific data
   loss window and retain the old environment until acceptance.
6. Restore service only after authorization and application acceptance.
   Monitor errors, queue state and security. Take a fresh verified backup
   and schedule another drill.

Production is not enabled by default. If you already have the separately
configured Phase 7.5 production stack, use the explicit --stack production
option (before the action) and its separate backup directory; no production
actions were performed when creating this package. The Windows schedule is
appropriate for the local lab, not a production uptime guarantee.

## 7. Final verification

- [ ] Existing app and database healthy.
- [ ] Phase 7.6 tests pass.
- [ ] Manual backup completes with database.sql.gz and manifest.json.
- [ ] SHA-256 and gzip integrity verification passes.
- [ ] Actual isolated MySQL restore passes including stored procedures and row counts.
- [ ] Original container/volume and application records unchanged.
- [ ] Retention dry-run reviewed; optional explicit deletion verified on disposable backups.
- [ ] Daily task registers, completes and produces a new verified backup.
- [ ] Backup location access-controlled and encrypted; offsite copy and image verified.
- [ ] Record actual RPO/RTO observations and review Git changes. No secrets or backup files tracked.

Packaging environment ran stdlib tests but had no Docker/MySQL server or
Windows Task Scheduler. Live dump, restore, scheduler registration and
production cutover are not verified here. No user's database, files,
credentials, tasks or Docker containers were modified.
