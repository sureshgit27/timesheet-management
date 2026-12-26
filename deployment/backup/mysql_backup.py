"""Logical MySQL backups and isolated restore drills for the Phase 7.5 stack.

Host-side, stdlib only. Docker operator permissions required. No application
database mutations, no host MySQL access, no production cutover automation.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Timer
import time
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[2]
DB = "timesheet_db"
SCHEMA_HEAD = "0005_notifications"
PROJECTS = {"local": "timesheet-lab", "production": "timesheet-production"}
BUNDLE = re.compile(r"backup-\d{8}T\d{6}Z-[a-f0-9]{8}\Z")
ID = re.compile(r"[a-f0-9]{12,64}\Z")
IMAGE = re.compile(r"sha256:[a-f0-9]{64}\Z")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
HASH = re.compile(r"[a-f0-9]{64}\Z")
REQUIRED_TABLES = {
    "alembic_version", "approval_events", "audit_logs", "auth_rate_limits", "clients",
    "notification_email_jobs", "notifications", "password_reset_tokens",
    "project_assignments", "projects", "refresh_tokens", "tasks", "timesheet_entries",
    "timesheets", "users",
}
REQUIRED_ROUTINES = {"sp_ts_approved_csv", "sp_ts_project_hours", "sp_ts_report_summary"}
REQUIRED_VIEW = "vw_ts_approved_entries"
CHUNK = 1024 * 1024
DEFAULT_TIMEOUT = 1800

# Passwords never enter command arguments, SQL, logs, archive or host files.
# The generated Phase 7.5 credentials are 64 lowercase hex characters.
ROOT_CONFIG = """
set -eu
umask 077
case "${MYSQL_ROOT_PASSWORD:-}" in ''|*[!0123456789abcdef]*) exit 11;; esac
[ "${#MYSQL_ROOT_PASSWORD}" -eq 64 ] || exit 11
cfg=$(mktemp)
trap 'rm -f "$cfg"' 0
printf '[client]\\nuser=root\\npassword=%s\\nprotocol=socket\\n' "$MYSQL_ROOT_PASSWORD" > "$cfg"
"""
APP_CONFIG = """
set -eu
umask 077
case "${TS_APP_DB_PASSWORD:-}" in ''|*[!0123456789abcdef]*) exit 11;; esac
[ "${#TS_APP_DB_PASSWORD}" -eq 64 ] || exit 11
cfg=$(mktemp)
trap 'rm -f "$cfg"' 0
printf '[client]\\nuser=timesheet_app\\npassword=%s\\nprotocol=TCP\\nhost=127.0.0.1\\n' "$TS_APP_DB_PASSWORD" > "$cfg"
"""
MYSQL_QUERY = ROOT_CONFIG + 'mysql --defaults-extra-file="$cfg" --batch --raw --skip-column-names --connect-timeout=5 "$@"\n'
APP_QUERY = APP_CONFIG + 'mysql --defaults-extra-file="$cfg" --batch --raw --skip-column-names --connect-timeout=3 "$@"\n'
DUMP = ROOT_CONFIG + '''mysqldump --defaults-extra-file="$cfg" --single-transaction --quick --skip-lock-tables \\
  --routines --events --triggers --no-tablespaces --set-gtid-purged=OFF \\
  --hex-blob --default-character-set=utf8mb4 --databases timesheet_db
'''
RESTORE = ROOT_CONFIG + 'mysql --defaults-extra-file="$cfg" --binary-mode=1 --default-character-set=utf8mb4 --database=timesheet_db\n'


class BackupError(Exception):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_text(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise BackupError("Invalid manifest timestamp")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise BackupError("Invalid manifest timestamp") from None


def safe_name(value: str) -> str:
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise BackupError("Unexpected database object name")
    return value


def quote_ident(value: str) -> str:
    return "`" + safe_name(value) + "`"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def managed_root(base: Path, project: str) -> Path:
    base = base.expanduser().resolve()
    if base == ROOT or base.is_relative_to(ROOT):
        raise BackupError("Backups must be stored outside the Git repository")
    # Resolve again after appending the stack to detect symlink redirection.
    path = (base / project).resolve()
    if not path.is_relative_to(base) or path.is_relative_to(ROOT):
        raise BackupError("Unsafe backup directory")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise BackupError("Restrict backup directory permissions to 0700")
    return path


@contextmanager
def operation_lock(root: Path):
    lock = root / ".operation-lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise BackupError("Backup operation in progress, or stale lock; check running tasks first") from None
    try:
        yield
    finally:
        lock.rmdir()


def command(args: list[str], *, timeout: int = 60, env=None, label="Docker command") -> str:
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=timeout, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise BackupError(f"{label} could not complete") from None
    if result.returncode:
        raise BackupError(f"{label} failed (exit {result.returncode})")
    return result.stdout.decode("utf-8", errors="strict").strip()


@contextmanager
def stream_process(args: list[str], *, source=False, timeout=DEFAULT_TIMEOUT):
    """Kill the Docker client on timeout; never log SQL or stderr."""
    try:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL if source else subprocess.PIPE,
                                stdout=subprocess.PIPE if source else subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError:
        raise BackupError("Could not start Docker streaming command") from None
    expired = Event()

    def abort():
        expired.set()
        if proc.poll() is None:
            proc.kill()

    timer = Timer(timeout, abort)
    timer.daemon = True
    timer.start()
    try:
        yield proc.stdout if source else proc.stdin
        if not source and proc.stdin:
            proc.stdin.close()
        code = proc.wait()
        if expired.is_set() or code:
            raise BackupError("Database transfer timed out or failed; no successful result published")
    except (OSError, EOFError):
        raise BackupError("Database transfer failed; no successful result published") from None
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for stream in (proc.stdin, proc.stdout):
            if stream and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass


class Docker:
    def __init__(self, executable: str, stack: str):
        self.executable = executable
        self.stack = stack
        self.project = PROJECTS[stack]

    def args(self, *args: str) -> list[str]:
        return [self.executable, *args]

    def compose(self, *args: str) -> list[str]:
        prod = self.stack == "production"
        env = ROOT / (".env.docker.production" if prod else ".env.docker")
        result = self.args("compose", "--project-directory", str(ROOT), "--env-file", str(env),
                           "-p", self.project, "-f", str(ROOT / "compose.yaml"))
        if prod:
            result += ["-f", str(ROOT / "compose.production.yaml")]
        return result + list(args)

    def source(self) -> tuple[str, str]:
        cid = command(self.compose("ps", "-q", "db"), label="Find running source database")
        if not ID.fullmatch(cid):
            raise BackupError("Expected exactly one running database container")
        health = command(self.args("inspect", "--format", "{{.State.Health.Status}}", cid),
                         label="Check source health")
        if health != "healthy":
            raise BackupError("Source database must be healthy")
        image = command(self.args("inspect", "--format", "{{.Image}}", cid), label="Read source image")
        if not IMAGE.fullmatch(image):
            raise BackupError("Unexpected source image ID")
        return cid, image

    def exec(self, cid: str, script: str, *args: str) -> list[str]:
        if not ID.fullmatch(cid):
            raise BackupError("Invalid container identity")
        return self.args("exec", "-i", cid, "sh", "-ec", script, "sh", *args)

    def query(self, cid: str, sql: str, *, app=False, timeout=60) -> list[list[str]]:
        out = command(self.exec(cid, APP_QUERY if app else MYSQL_QUERY, "--execute=" + sql),
                      timeout=timeout, label="Read-only database query")
        return [line.split("\t") for line in out.splitlines()] if out else []


def snapshot(docker: Docker, cid: str) -> dict:
    q = lambda sql: docker.query(cid, sql)
    versions = q("SELECT version_num FROM timesheet_db.alembic_version ORDER BY version_num")
    if versions != [[SCHEMA_HEAD]]:
        raise BackupError("Expected Phase 7.4 migration head; upgrade the backup contract for new migrations")
    server = q("SELECT VERSION()")
    if len(server) != 1 or len(server[0]) != 1 or not re.match(r"^8\.", server[0][0]):
        raise BackupError("Unexpected MySQL server version")
    rows = q("SELECT TABLE_TYPE,TABLE_NAME,COALESCE(ENGINE,'') FROM information_schema.TABLES "
             "WHERE TABLE_SCHEMA='timesheet_db' ORDER BY TABLE_TYPE,TABLE_NAME")
    # CLI strips trailing whitespace; views may have a NULL engine.
    tables, views = [], []
    for row in rows:
        if len(row) not in (2, 3):
            raise BackupError("Unexpected table inventory")
        kind, name = row[:2]
        safe_name(name)
        if kind == "BASE TABLE" and len(row) == 3 and row[2].lower() == "innodb":
            tables.append(name)
        elif kind == "VIEW":
            views.append(name)
        else:
            raise BackupError("All backup data tables must use InnoDB")
    routines = q("SELECT ROUTINE_TYPE,ROUTINE_NAME FROM information_schema.ROUTINES "
                 "WHERE ROUTINE_SCHEMA='timesheet_db' ORDER BY ROUTINE_TYPE,ROUTINE_NAME")
    triggers = q("SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
                 "WHERE TRIGGER_SCHEMA='timesheet_db' ORDER BY TRIGGER_NAME")
    events = q("SELECT EVENT_NAME FROM information_schema.EVENTS "
               "WHERE EVENT_SCHEMA='timesheet_db' ORDER BY EVENT_NAME")
    result = {"revision": versions[0][0], "mysql_version": server[0][0],
              "tables": tables, "views": views, "routines": routines,
              "triggers": [x[0] for x in triggers], "events": [x[0] for x in events]}
    validate_snapshot(result)
    return result


def validate_snapshot(value: dict) -> None:
    if not isinstance(value, dict) or value.get("revision") != SCHEMA_HEAD:
        raise BackupError("Unsupported schema revision")
    if not isinstance(value.get("mysql_version"), str) or not value["mysql_version"].startswith("8."):
        raise BackupError("Unsupported MySQL version")
    for key in ("tables", "views", "triggers", "events"):
        entries = value.get(key)
        if not isinstance(entries, list):
            raise BackupError("Invalid schema inventory")
        for name in entries:
            safe_name(name)
        if len(set(entries)) != len(entries):
            raise BackupError("Duplicate schema inventory item")
    if not REQUIRED_TABLES <= set(value["tables"]) or REQUIRED_VIEW not in value["views"]:
        raise BackupError("Required Phase 7.4 tables or view missing")
    routines = value.get("routines")
    if not isinstance(routines, list):
        raise BackupError("Invalid routine inventory")
    names = set()
    for item in routines:
        if not isinstance(item, list) or len(item) != 2 or item[0] not in ("PROCEDURE", "FUNCTION"):
            raise BackupError("Invalid routine inventory")
        safe_name(item[1])
        if item[0] == "PROCEDURE":
            names.add(item[1])
    if not REQUIRED_ROUTINES <= names:
        raise BackupError("Phase 6 stored procedures missing")


def bundle_path(root: Path, name: str) -> Path:
    if not BUNDLE.fullmatch(name):
        raise BackupError("Use a generated backup bundle name")
    path = root / name
    if path.is_symlink() or not path.is_dir() or path.resolve().parent != root:
        raise BackupError("Backup bundle is missing or unsafe")
    return path


def verify_bundle(path: Path, project: str) -> dict:
    if not BUNDLE.fullmatch(path.name) or path.is_symlink():
        raise BackupError("Invalid bundle path")
    meta = path / "manifest.json"
    archive = path / "database.sql.gz"
    for item in (meta, archive):
        if item.is_symlink() or not item.is_file() or item.resolve().parent != path.resolve():
            raise BackupError("Missing or unsafe bundle file")
    if meta.stat().st_size > 1_000_000:
        raise BackupError("Manifest too large")
    try:
        manifest = json.loads(meta.read_text(encoding="utf-8"))
        if (not isinstance(manifest, dict) or manifest.get("format") != 1
                or manifest.get("project") != project or manifest.get("database") != DB
                or manifest.get("bundle") != path.name or manifest.get("archive") != archive.name):
            raise BackupError("Manifest identity mismatch")
        created = parse_utc(manifest["created_utc"])
        if created.strftime("%Y%m%dT%H%M%SZ") != path.name[7:23]:
            raise BackupError("Bundle timestamp mismatch")
        if not IMAGE.fullmatch(manifest["image"]) or not HASH.fullmatch(manifest["sha256"]):
            raise BackupError("Invalid image or digest")
        if type(manifest["compressed_bytes"]) is not int or type(manifest["sql_bytes"]) is not int:
            raise BackupError("Invalid backup sizes")
        if manifest["sql_bytes"] <= 0 or manifest["compressed_bytes"] != archive.stat().st_size:
            raise BackupError("Backup size mismatch")
        validate_snapshot(manifest["schema"])
        if sha256_file(archive) != manifest["sha256"]:
            raise BackupError("SHA-256 mismatch")
        count = 0
        with gzip.open(archive, "rb") as stream:
            for block in iter(lambda: stream.read(CHUNK), b""):
                count += len(block)
                if count > manifest["sql_bytes"]:
                    raise BackupError("Uncompressed size mismatch")
        if count != manifest["sql_bytes"]:
            raise BackupError("Uncompressed size mismatch")
        return manifest
    except (KeyError, TypeError, ValueError, OSError, EOFError, zlib.error) as exc:
        raise BackupError(f"Backup integrity verification failed ({type(exc).__name__})") from None


def write_history(root: Path, line: str) -> None:
    # Only controlled metadata/status here, never SQL, credentials or exception values.
    with (root / "history.log").open("a", encoding="utf-8") as f:
        f.write(f"{utc_text(utc_now())} {line}\n")


def backup(docker: Docker, root: Path, timeout: int) -> Path:
    cid, image = docker.source()
    started = utc_now()
    schema = snapshot(docker, cid)
    name = f"backup-{started.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    tmp_parent = Path(tempfile.mkdtemp(prefix=".partial-", dir=root))
    stage = tmp_parent / name
    stage.mkdir(mode=0o700)
    final = root / name
    try:
        archive = stage / "database.sql.gz"
        sql_bytes = 0
        with gzip.open(archive, "wb", compresslevel=6) as out:
            with stream_process(docker.exec(cid, DUMP), source=True, timeout=timeout) as inp:
                for block in iter(lambda: inp.read(CHUNK), b""):
                    out.write(block)
                    sql_bytes += len(block)
        if not sql_bytes:
            raise BackupError("Empty database dump")
        if snapshot(docker, cid) != schema:
            raise BackupError("Schema inventory changed during backup")
        manifest = {"format": 1, "database": DB, "project": docker.project,
                    "bundle": name, "created_utc": utc_text(started), "image": image,
                    "archive": archive.name, "sha256": sha256_file(archive),
                    "compressed_bytes": archive.stat().st_size, "sql_bytes": sql_bytes,
                    "schema": schema}
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        verify_bundle(stage, docker.project)
        if final.exists():
            raise BackupError("Bundle already exists")
        stage.rename(final)
        write_history(root, "BACKUP OK " + name)
        print(f"Backup verified: {final}\nCompressed bytes: {manifest['compressed_bytes']}")
        return final
    finally:
        shutil.rmtree(tmp_parent)


def bundles(root: Path) -> list[Path]:
    return sorted((x for x in root.iterdir()
                   if BUNDLE.fullmatch(x.name) and x.is_dir() and not x.is_symlink()
                   and x.resolve().parent == root), key=lambda x: x.name, reverse=True)


def choose_bundle(root: Path, name: str) -> Path:
    if name == "latest":
        found = bundles(root)
        if not found:
            raise BackupError("No completed backups found")
        return found[0]
    return bundle_path(root, name)


def prune(root: Path, project: str, days: int, keep: int, apply: bool) -> int:
    cutoff = utc_now() - timedelta(days=days)
    valid = []
    for path in bundles(root):
        try:
            data = verify_bundle(path, project)
        except BackupError:
            print(f"Preserving invalid/unverified bundle: {path.name}")
            continue
        valid.append((path, parse_utc(data["created_utc"])))
    removed = 0
    for path, created in valid[keep:]:
        if created >= cutoff:
            continue
        # Never recursively delete arbitrary files added to a backup folder.
        if {x.name for x in path.iterdir()} != {"database.sql.gz", "manifest.json"}:
            print(f"Preserving bundle with extra files: {path.name}")
            continue
        print(("Removing " if apply else "Would remove ") + path.name)
        if apply:
            verify_bundle(path, project)
            (path / "database.sql.gz").unlink()
            (path / "manifest.json").unlink()
            path.rmdir()
            write_history(root, "PRUNE " + path.name)
        removed += 1
    print(f"{removed} eligible backup(s); {'applied' if apply else 'dry run'}")
    return removed


def verify_restored(docker: Docker, cid: str, expected: dict) -> dict:
    actual = snapshot(docker, cid)
    if actual != expected:
        raise BackupError("Restored schema inventory differs from backup")
    # Source row counts can change during an online dump; report restored counts
    # rather than falsely claiming equality with non-transactional measurements.
    for name in actual["tables"] + actual["views"]:
        rows = docker.query(cid, f"CHECK TABLE timesheet_db.{quote_ident(name)}", timeout=DEFAULT_TIMEOUT)
        if not rows or any(len(x) != 4 or x[2].lower() in ("error", "warning") for x in rows):
            raise BackupError("CHECK TABLE failed on restored database")
        if not any(x[2].lower() == "status" and x[3].upper() == "OK" for x in rows):
            raise BackupError("CHECK TABLE did not report OK")
    counts = {}
    for name in actual["tables"]:
        rows = docker.query(cid, f"SELECT COUNT(*) FROM timesheet_db.{quote_ident(name)}",
                            timeout=DEFAULT_TIMEOUT)
        counts[name] = int(rows[0][0])
    # Verify representative FK integrity even though dumps suspend FK checks.
    checks = [
        "SELECT COUNT(*) FROM timesheet_db.timesheet_entries e LEFT JOIN timesheet_db.timesheets s "
        "ON s.id=e.timesheet_id AND s.employee_id=e.employee_id WHERE s.id IS NULL",
        "SELECT COUNT(*) FROM timesheet_db.timesheet_entries e LEFT JOIN timesheet_db.tasks t "
        "ON t.id=e.task_id AND t.project_id=e.project_id WHERE t.id IS NULL",
        "SELECT COUNT(*) FROM timesheet_db.timesheet_entries e LEFT JOIN timesheet_db.project_assignments a "
        "ON a.project_id=e.project_id AND a.employee_id=e.employee_id WHERE a.project_id IS NULL",
        "SELECT COUNT(*) FROM timesheet_db.notifications n LEFT JOIN timesheet_db.users u "
        "ON u.id=n.recipient_id WHERE u.id IS NULL",
        "SELECT COUNT(*) FROM timesheet_db.notification_email_jobs j LEFT JOIN timesheet_db.notifications n "
        "ON n.id=j.notification_id WHERE n.id IS NULL",
    ]
    for sql in checks:
        if docker.query(cid, sql, timeout=DEFAULT_TIMEOUT) != [["0"]]:
            raise BackupError("Restored relational-integrity check failed")
    docker.query(cid, "SELECT COUNT(*) FROM timesheet_db.vw_ts_approved_entries", app=True,
                 timeout=DEFAULT_TIMEOUT)
    # Test invoker routine when an active admin exists, without printing report contents.
    admin = docker.query(cid, "SELECT id FROM timesheet_db.users WHERE role='admin' AND is_active=1 ORDER BY id LIMIT 1")
    if admin:
        actor = int(admin[0][0])
        docker.query(cid, f"CALL timesheet_db.sp_ts_report_summary({actor},'2000-01-03','2000-01-10')",
                     app=True, timeout=DEFAULT_TIMEOUT)
        for routine in ("sp_ts_approved_csv", "sp_ts_project_hours"):
            docker.query(cid, f"CALL timesheet_db.{routine}({actor},'2000-01-03','2000-01-10',1)",
                         app=True, timeout=DEFAULT_TIMEOUT)
    return counts


def create_isolated(docker: Docker, image: str, name: str, token: str) -> str:
    credentials = {k: secrets.token_hex(32) for k in ("MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "TS_APP_DB_PASSWORD")}
    env = dict(os.environ, **credentials)
    # No bind mounts, no network, random disposable credentials, no real app or worker.
    args = docker.args("run", "-d", "--pull", "never", "--network", "none", "--name", name,
                       "--label", f"timesheet.backup.drill={token}",
                       "--env", "MYSQL_ROOT_PASSWORD", "--env", "MYSQL_PASSWORD",
                       "--env", "TS_APP_DB_PASSWORD", "--env", "MYSQL_ROOT_HOST=localhost",
                       "--env", "MYSQL_DATABASE=timesheet_db", "--env", "MYSQL_USER=timesheet_migrate",
                       image, "--event-scheduler=OFF")
    cid = command(args, env=env, timeout=120, label="Create isolated restore container")
    if not ID.fullmatch(cid):
        raise BackupError("Restore container identity could not be verified")
    return cid


def verify_isolated(docker: Docker, cid: str, token: str) -> None:
    label = command(docker.args("inspect", "--format", '{{index .Config.Labels "timesheet.backup.drill"}}', cid),
                    label="Verify restore container label")
    network = command(docker.args("inspect", "--format", "{{.HostConfig.NetworkMode}}", cid),
                      label="Verify restore network isolation")
    if label != token or network != "none":
        raise BackupError("Restore container isolation check failed")
    raw = command(docker.args("inspect", "--format", "{{json .Mounts}}", cid), label="Check restore mounts")
    mounts = json.loads(raw)
    if any(x.get("Type") != "volume" or x.get("Destination") != "/var/lib/mysql" for x in mounts):
        raise BackupError("Unexpected storage attached to restore container")
    if len(mounts) != 1:
        raise BackupError("Expected exactly one newly allocated MySQL volume")


def restore_drill(docker: Docker, root: Path, path: Path, timeout: int, keep: bool) -> dict:
    manifest = verify_bundle(path, docker.project)
    token = uuid.uuid4().hex
    name = "timesheet-restore-" + token[:12]
    cid = None
    success = False
    start = time.monotonic()
    try:
        print(f"Creating isolated restore container: {name}", flush=True)
        cid = create_isolated(docker, manifest["image"], name, token)
        verify_isolated(docker, cid, token)
        deadline = time.monotonic() + 180
        # TCP app-account query succeeds only once final MySQL server is running.
        while True:
            try:
                if docker.query(cid, "SELECT 1", app=True, timeout=10) == [["1"]]:
                    break
            except BackupError:
                pass
            if time.monotonic() >= deadline:
                raise BackupError("Restore MySQL initialization timed out")
            time.sleep(3)
        empty = docker.query(cid, "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='timesheet_db'")
        if empty != [["0"]]:
            raise BackupError("Restore requires a new empty database")
        verify_isolated(docker, cid, token)
        with gzip.open(path / "database.sql.gz", "rb") as inp:
            with stream_process(docker.exec(cid, RESTORE), timeout=timeout) as out:
                shutil.copyfileobj(inp, out, CHUNK)
        counts = verify_restored(docker, cid, manifest["schema"])
        elapsed = round(time.monotonic() - start, 2)
        success = True
        print("Restore verified. Restored table row counts:")
        for table, count in sorted(counts.items()):
            print(f"  {table}: {count}")
        print(f"Restore drill duration: {elapsed:.2f} seconds")
        write_history(root, f"RESTORE OK {path.name} seconds={elapsed}")
        return counts
    finally:
        if cid is not None:
            # Never remove by project name, never prune volumes; only our labeled ID.
            try:
                verify_isolated(docker, cid, token)
                if keep and success:
                    print(f"Retained isolated restore container: {name} ({cid})")
                    print(f"After review, remove this drill only: docker rm -f -v {cid}")
                else:
                    command(docker.args("rm", "-f", "-v", cid), label="Remove isolated restore container", timeout=120)
                    print("Isolated restore container and anonymous data volume removed.")
            except (BackupError, ValueError):
                print(f"WARNING: could not safely clean up drill {name}; inspect its label and storage manually.", file=sys.stderr)
                if success:
                    raise BackupError("Restore passed but drill cleanup is unverified") from None
        elif not success:
            print(f"If Docker created {name} despite an error, inspect it manually; no live container was removed.", file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stack", choices=PROJECTS, default="local")
    parser.add_argument("--backup-dir", type=Path, default=Path.home() / "timesheet-backups")
    parser.add_argument("--docker-exe", default="docker")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    sub = parser.add_subparsers(dest="action", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--retain-days", type=int, help="After successful backup, prune old verified bundles")
    b.add_argument("--keep-last", type=int, default=7)
    sub.add_parser("list")
    for action in ("verify", "restore-drill"):
        p = sub.add_parser(action)
        p.add_argument("--bundle", default="latest")
        if action == "restore-drill":
            p.add_argument("--keep", action="store_true", help="Keep successful isolated drill for inspection")
    p = sub.add_parser("prune")
    p.add_argument("--older-than-days", type=int, default=30)
    p.add_argument("--keep-last", type=int, default=7)
    p.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if not 60 <= args.timeout <= 14400:
        parser.error("--timeout must be 60–14400 seconds")
    for key in ("retain_days", "older_than_days", "keep_last"):
        value = getattr(args, key, None)
        if value is not None and not 1 <= value <= 3650:
            parser.error(f"Invalid {key}")
    docker = Docker(args.docker_exe, args.stack)
    root = None
    try:
        root = managed_root(args.backup_dir, docker.project)
        with operation_lock(root):
            if args.action == "backup":
                backup(docker, root, args.timeout)
                if args.retain_days is not None:
                    prune(root, docker.project, args.retain_days, args.keep_last, True)
            elif args.action == "list":
                for item in bundles(root):
                    print(item.name)
            elif args.action == "verify":
                path = choose_bundle(root, args.bundle)
                manifest = verify_bundle(path, docker.project)
                print(f"Verified SHA-256 and gzip integrity: {path.name}\nSchema: {manifest['schema']['revision']}")
            elif args.action == "restore-drill":
                restore_drill(docker, root, choose_bundle(root, args.bundle), args.timeout, args.keep)
            elif args.action == "prune":
                prune(root, docker.project, args.older_than_days, args.keep_last, args.apply)
        return 0
    except (BackupError, OSError, ValueError, EOFError, KeyboardInterrupt) as exc:
        message = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
        print(f"FAILED: {message}", file=sys.stderr)
        if root is not None:
            try:
                write_history(root, f"{args.action.upper()} FAILED")
            except OSError:
                pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
