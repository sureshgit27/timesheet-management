"""Local Timesheet Management release verification; never provisions/migrates a database.

Run with backend/.venv Python from any directory. Default: read-only database
integrity + in-process API probes + installed frontend/build/Git configuration.
--full also runs the existing regression suites against the LOCAL test database
(the existing MySQL fixtures use rollback-only transactions) and rebuilds dist.
Do not run against production. No credentials, tokens, rows or SQL URLs are
included in the JSON evidence. No automatic git commits, tags, updates or fixes.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
EXPECTED_TABLES = {
    "users", "clients", "projects", "tasks", "project_assignments",
    "timesheets", "timesheet_entries", "approval_events", "refresh_tokens", "audit_logs",
}
EXPECTED_CHECKS = {
    "ck_projects_valid_dates", "ck_projects_nonnegative_rate",
    "ck_timesheets_status_dates", "ck_timesheets_monday_start",
    "ck_approval_events_rejection_comment",
    "ck_timesheet_entries_valid_day", "ck_timesheet_entries_nonnegative_rate",
    "ck_timesheet_entries_valid_hours",
}
# These are intentionally aggregate-only and use the actual Phase 2 table/column names.
# Historical entries may refer to inactive assignments/tasks/projects; that is valid.
INTEGRITY_QUERIES = {
    "duplicate employee-week sheets": """
        SELECT COUNT(*) FROM (
          SELECT employee_id, week_start FROM timesheets
          GROUP BY employee_id, week_start HAVING COUNT(*) > 1
        ) AS duplicate_groups
    """,
    "duplicate daily project-task entries": """
        SELECT COUNT(*) FROM (
          SELECT timesheet_id, project_id, task_id, day_index FROM timesheet_entries
          GROUP BY timesheet_id, project_id, task_id, day_index HAVING COUNT(*) > 1
        ) AS duplicate_groups
    """,
    "daily totals exceeding 24 hours": """
        SELECT COUNT(*) FROM (
          SELECT timesheet_id, day_index FROM timesheet_entries
          GROUP BY timesheet_id, day_index HAVING SUM(hours) > 24
        ) AS excessive_days
    """,
    "invalid daily entry values": """
        SELECT COUNT(*) FROM timesheet_entries
        WHERE day_index NOT BETWEEN 0 AND 6 OR hours <= 0 OR hours > 24
          OR hourly_rate < 0 OR (is_billable = 0 AND hourly_rate <> 0)
    """,
    "mismatched entry ownership, task, or assignment": """
        SELECT COUNT(*) FROM timesheet_entries e
        LEFT JOIN timesheets s ON s.id=e.timesheet_id AND s.employee_id=e.employee_id
        LEFT JOIN tasks t ON t.id=e.task_id AND t.project_id=e.project_id
        LEFT JOIN project_assignments a ON a.project_id=e.project_id AND a.employee_id=e.employee_id
        WHERE s.id IS NULL OR t.id IS NULL OR a.project_id IS NULL
    """,
    "timesheets with invalid dates or status timestamps": """
        SELECT COUNT(*) FROM timesheets
        WHERE WEEKDAY(week_start) <> 0 OR NOT (
            (status='draft' AND submitted_at IS NULL AND reviewed_at IS NULL)
            OR (status='submitted' AND submitted_at IS NOT NULL AND reviewed_at IS NULL)
            OR (status IN ('approved','rejected') AND submitted_at IS NOT NULL
                AND reviewed_at IS NOT NULL AND reviewed_at >= submitted_at)
        )
    """,
    "reviewable or approved timesheets without entries": """
        SELECT COUNT(*) FROM timesheets s
        WHERE status IN ('submitted','approved') AND NOT EXISTS (
            SELECT 1 FROM timesheet_entries e WHERE e.timesheet_id=s.id
        )
    """,
    "invalid timesheet employee or approver roles": """
        SELECT COUNT(*) FROM timesheets s
        LEFT JOIN users e ON e.id=s.employee_id
        LEFT JOIN users a ON a.id=s.approver_id
        WHERE e.id IS NULL OR e.role <> 'employee'
          OR (s.status <> 'draft' AND
              (a.id IS NULL OR a.role <> 'manager' OR a.id=e.id))
    """,
    "review history inconsistent with current status": """
        SELECT COUNT(*) FROM timesheets s
        LEFT JOIN approval_events a ON a.id = (
            SELECT MAX(h.id) FROM approval_events h WHERE h.timesheet_id=s.id
        )
        WHERE s.status IN ('submitted','approved','rejected')
          AND (a.id IS NULL OR a.action <> s.status
            OR (a.action='submitted' AND a.actor_id<>s.employee_id)
            OR (a.action IN ('approved','rejected') AND
                (s.approver_id IS NULL OR a.actor_id<>s.approver_id)))
    """,
    "rejection events missing comments": """
        SELECT COUNT(*) FROM approval_events
        WHERE action='rejected' AND (comment IS NULL OR LENGTH(TRIM(comment))=0)
    """,
    "project ownership or employee assignment role mismatch": """
        SELECT (
          (SELECT COUNT(*) FROM projects p LEFT JOIN users u ON u.id=p.manager_id
           WHERE u.id IS NULL OR u.role<>'manager')
          +
          (SELECT COUNT(*) FROM project_assignments a LEFT JOIN users u ON u.id=a.employee_id
           WHERE u.id IS NULL OR u.role<>'employee')
        )
    """,
    "invalid refresh-token digest length": """
        SELECT COUNT(*) FROM refresh_tokens
        WHERE LENGTH(token_hash) <> 64
    """,
}
PROTECTED_ROUTES = (
    "/auth/me", "/users", "/clients", "/projects", "/timesheets",
    "/approvals/pending", "/reports/summary", "/reports/approved.csv",
)
SECRET_KEY_PATTERN = re.compile(
    r"(?:SECRET|PASSWORD|PASSWD|TOKEN|PRIVATE_KEY|DATABASE_URL|DB_USER|DB_HOST|DB_NAME)",
    flags=re.IGNORECASE,
)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class CheckError(Exception):
    """Only messages explicitly constructed here may enter evidence reports."""


def require(condition, message):
    if not condition:
        raise CheckError(message)


@dataclass(frozen=True)
class Result:
    check: str
    status: str
    detail: str


class Evidence:
    def __init__(self):
        self.results: list[Result] = []

    def add(self, check, status, detail):
        self.results.append(Result(check, status, detail))
        print(f"[{status:4}] {check}: {detail}", flush=True)

    def run(self, name, action):
        try:
            detail = action()
        except CheckError as exc:
            self.add(name, "FAIL", str(exc))
            return False
        except Exception as exc:
            # Exception messages can contain DB URLs, row parameters or credentials.
            self.add(name, "FAIL", f"{type(exc).__name__}; inspect local configuration/logs.")
            return False
        self.add(name, "PASS", detail or "Verified")
        return True

    def failed(self):
        return any(item.status == "FAIL" for item in self.results)

    def write(self, path, full, live, expected):
        status = "FAIL" if self.failed() else (
            "PASS WITH WARNINGS" if any(r.status == "WARN" for r in self.results) else "PASS"
        )
        payload = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "full" if full else "read-only",
            "live_http_probes": live,
            "expected_version": expected,
            "result": status,
            "production_deployment_certified": False,
            "results": [asdict(item) for item in self.results],
        }
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Refuse to overwrite an existing verification record.
        with path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        print(f"\nRESULT: {status}. Evidence: {path.name}")
        print("Functional local verification is not a production security certification.")


def command(argv, cwd, env=None, timeout=600):
    # No user-supplied shell text and no credentials in command arguments.
    # On Windows, npm.cmd is resolved using shutil.which.
    result = subprocess.run(
        list(map(str, argv)), cwd=cwd, env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    return result.returncode, ANSI.sub("", result.stdout + "\n" + result.stderr)


def passed_count(output, *, vitest=False):
    plain = ANSI.sub("", output)
    pattern = r"(?m)^\s*Tests\s+(\d+)\s+passed\b" if vitest else r"(\d+)\s+passed\b"
    matches = re.findall(pattern, plain)
    return int(matches[-1]) if matches else 0


def is_sensitive_project_path(name):
    parts = name.replace("\\", "/").lower().split("/")
    filename = parts[-1]
    if filename == ".env" or filename.startswith(".env."):
        return not (
            filename.endswith((".example", ".sample", ".template"))
        )
    return (
        filename.endswith((".pem", ".key", ".pfx", ".p12", ".jks"))
        or ".venv" in parts
        or "node_modules" in parts
        or (len(parts) >= 2 and parts[0] == "frontend" and parts[1] == "dist")
        or filename.endswith((".sqlite", ".sqlite3", ".db", ".sql.gz"))
    )


def weak_secret(value):
    # A minimum-size and obvious-placeholder check is not an entropy audit.
    compact = re.sub(r"[^a-z0-9]", "", str(value).casefold())
    placeholders = ("changeme", "replaceme", "yoursecret", "yoursupersecret",
                    "devsecret", "developmentsecret", "examplejwt", "defaultsecret")
    return any(word in compact for word in placeholders) or len(set(str(value))) < 8


def allowed_origin(value):
    parsed = urlsplit(str(value))
    return bool(
        parsed.scheme in ("http", "https") and parsed.hostname
        and not parsed.username and not parsed.password and not parsed.path
        and not parsed.query and not parsed.fragment
        and "*" not in str(value)
    )


def check_project_files():
    required = [
        BACKEND / "app" / "main.py", BACKEND / "app" / "core" / "config.py",
        BACKEND / "alembic" / "versions" / "0001_timesheet_schema.py",
        BACKEND / "alembic.ini", BACKEND / "tests" / "test_phase2_database.py",
        BACKEND / "tests" / "test_phase3_api.py", BACKEND / "tests" / "test_phase5_reports.py",
        FRONTEND / "package.json", FRONTEND / "package-lock.json", FRONTEND / "src" / "App.jsx",
    ]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.is_file()]
    require(not missing, "Missing required source files: " + ", ".join(missing))
    return "Phase 1-5 project layout present."


def read_frontend_version():
    manifest = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8-sig"))
    lock = json.loads((FRONTEND / "package-lock.json").read_text(encoding="utf-8-sig"))
    version = manifest.get("version")
    require(bool(version), "Frontend package version is missing.")
    require(lock.get("version") == version and lock.get("packages", {}).get("", {}).get("version") == version,
            "package.json and package-lock.json versions differ.")
    return version


def git_checks(evidence):
    git = shutil.which("git")
    if not git:
        evidence.add("Git release hygiene", "WARN", "Git not found; verify source/secret exclusions manually.")
        return
    code, output = command([git, "rev-parse", "--show-toplevel"], ROOT, timeout=15)
    if code != 0 or Path(output.strip()).resolve() != ROOT:
        evidence.add("Git release hygiene", "WARN", "Project root is not a Git root; review source control before release.")
        return
    def tracked():
        # Use separate stdout; do not include filenames or source contents in evidence.
        result = subprocess.run([git, "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=15)
        require(result.returncode == 0, "Unable to inspect tracked filenames.")
        names = result.stdout.decode("utf-8", errors="replace").split("\0")
        bad = [name for name in names if name and is_sensitive_project_path(name)]
        require(not bad, f"{len(bad)} sensitive/generated path(s) are tracked. Inspect git ls-files locally; remove them safely before release.")
        return "No tracked environment, private-key, virtualenv, dependency, database or frontend dist paths detected."
    evidence.run("Git tracked-file hygiene", tracked)
    def ignored():
        actual = [ROOT / ".env", BACKEND / ".env", FRONTEND / ".env"]
        actual += list(FRONTEND.glob(".env.*")) + list(BACKEND.glob(".env.*"))
        missing = []
        for path in actual:
            if path.is_file() and is_sensitive_project_path(path.name):
                code, _ = command([git, "check-ignore", "-q", "--", path.relative_to(ROOT)], ROOT, timeout=15)
                if code != 0:
                    missing.append(path)
        require(not missing, f"{len(missing)} real environment file(s) are not ignored by Git.")
        return "Present private environment files are ignored."
    evidence.run("Git environment exclusion", ignored)
    code, output = command([git, "status", "--porcelain"], ROOT, timeout=15)
    if code:
        evidence.add("Git working tree", "WARN", "Could not inspect status; review before tagging.")
    elif output.strip():
        evidence.add("Git working tree", "WARN", "Working tree has changes; review and commit intentionally before tagging.")
    else:
        evidence.add("Git working tree", "PASS", "Working tree clean.")
    code, _ = command([git, "diff", "--check"], ROOT, timeout=15)
    evidence.add("Git diff whitespace", "PASS" if code == 0 else "WARN",
                 "No unstaged whitespace errors." if code == 0 else "Review git diff --check.")


def check_runtime_tools():
    require(sys.version_info >= (3, 10), "Use Python 3.10 or later in the existing backend virtual environment.")
    executable = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
    require(bool(executable and npm), "Node.js and npm must be available in PATH.")
    code, output = command([executable, "--version"], FRONTEND, timeout=15)
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", output.strip())
    require(code == 0 and match, "Cannot determine Node.js version.")
    major, minor, patch = map(int, match.groups())
    require((major == 20 and minor >= 19) or (major == 22 and minor >= 12) or major >= 24,
            "Node.js version does not match frontend engines (^20.19.0, ^22.12.0 or >=24.0.0).")
    code, _ = command([npm, "--version"], FRONTEND, timeout=15)
    require(code == 0, "npm is not working.")
    suffix = ".cmd" if os.name == "nt" else ""
    for binary in ("vite", "eslint", "vitest"):
        require((FRONTEND / "node_modules" / ".bin" / (binary + suffix)).is_file(),
                f"Missing local {binary} executable; stop Vite and run npm ci --include=dev.")
    return f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}, Node {major}.{minor}.{patch}; local build/test tools present."


def check_frontend_env():
    # Vite exposes VITE_* environment settings to client JS. Inspect names, never values.
    found = []
    for path in FRONTEND.glob(".env*"):
        if not path.is_file() or path.name.endswith((".example", ".sample", ".template")):
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"^\s*(?:export\s+)?(VITE_[A-Za-z0-9_]+)\s*=", line)
            if match and SECRET_KEY_PATTERN.search(match[1]):
                found.append(match[1])
    found.extend(k for k in os.environ if k.startswith("VITE_") and SECRET_KEY_PATTERN.search(k))
    require(not found, "Potential sensitive VITE_* variables found. Review names locally; never expose secrets to Vite.")
    return "No secret-like VITE_* names detected in local environment files/process."


def load_backend():
    # .env resolution in the project's Pydantic configuration relies on backend cwd.
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    from app.core.config import settings
    from app.db.session import engine
    return settings, engine


def check_local_target(settings, engine):
    require(settings.APP_ENV in ("development", "testing"), "Only local development/testing configuration is permitted.")
    require(engine.url.get_backend_name() == "mysql", "The release gate expects configured MySQL.")
    require(settings.DB_HOST == "127.0.0.1" and engine.url.host == "127.0.0.1"
            and settings.DB_NAME == "timesheet_db" and engine.url.database == "timesheet_db",
            "Database target differs from the Phase 2/3 local test guard. No database checks/tests executed.")
    return "Verified local-development MySQL target."


def check_config(evidence, settings, engine, frontend_version, expected):
    def credentials():
        require(bool(engine.url.username) and engine.url.username.casefold() != "root",
                "Configure a dedicated non-root MySQL application account.")
        require(bool(engine.url.password), "Database application password is empty.")
        secret = settings.JWT_SECRET_KEY.get_secret_value()
        algorithm = str(settings.JWT_ALGORITHM).upper()
        minimum = {"HS256": 32, "HS384": 48, "HS512": 64}.get(algorithm)
        require(minimum is not None, "Unexpected JWT signing algorithm; review configuration.")
        require(len(secret.encode("utf-8")) >= minimum and not weak_secret(secret),
                "JWT signing secret appears short or placeholder-like. Generate a unique strong secret without sharing it.")
        return "Dedicated non-root database account and JWT minimum-size/placeholder checks passed; no values printed."
    evidence.run("Credential configuration", credentials)
    def cors():
        origins = list(settings.CORS_ORIGINS)
        require(bool(origins) and all(allowed_origin(origin) for origin in origins),
                "CORS requires explicit valid origins, without wildcard or path.")
        require("http://localhost:5173" in origins,
                "The verified local frontend origin http://localhost:5173 is not configured.")
        return "Explicit local credentialed CORS origin is configured."
    evidence.run("CORS configuration", cors)
    def durations():
        require(int(settings.ACCESS_TOKEN_EXPIRE_MINUTES) > 0 and int(settings.REFRESH_TOKEN_EXPIRE_DAYS) > 0,
                "JWT expiry settings must be positive.")
        return "Both JWT lifetimes are positive."
    evidence.run("JWT expiry configuration", durations)
    if int(settings.ACCESS_TOKEN_EXPIRE_MINUTES) > 30:
        evidence.add("Access-token lifetime", "WARN", "Access-token lifetime exceeds 30 minutes; review logout/revocation exposure before deployment.")
    if settings.DEBUG:
        evidence.add("Debug configuration", "WARN", "Debug enabled in local environment; disable for production.")
    def versions():
        require(frontend_version is not None, "Frontend version check did not succeed.")
        backend_version = str(settings.APP_VERSION)
        require(backend_version == frontend_version,
                f"Backend {backend_version} and frontend {frontend_version} differ. Align APP_VERSION and package/lock versions, then rerun.")
        if expected:
            require(backend_version == expected, f"Expected release {expected}, found {backend_version}.")
        return f"Consistent application version {backend_version}."
    evidence.run("Release version alignment", versions)


def verify_database(evidence, settings, engine):
    from sqlalchemy import inspect, text
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from alembic.migration import MigrationContext
    try:
        with engine.connect() as connection:
            version, database, fk_checks, zone = connection.execute(
                text("SELECT VERSION(), DATABASE(), @@SESSION.foreign_key_checks, @@SESSION.time_zone")
            ).one()
            evidence.add("MySQL connection", "PASS", "Connected using the existing configured app engine.")
            def server_features():
                match = re.match(r"(\d+)\.(\d+)\.(\d+)", str(version))
                require(match and "mariadb" not in str(version).lower()
                        and tuple(map(int, match.groups())) >= (8, 0, 16),
                        "Use MySQL 8.0.16 or later with enforced CHECK constraints.")
                require(database == settings.DB_NAME, "Database name differs from configured target.")
                require(int(fk_checks) == 1, "Foreign-key checks are disabled in the database session.")
                require(str(zone) == "+00:00", "Database connection is not using the expected UTC session timezone.")
                return "MySQL " + ".".join(match.groups()) + "; FK checks enabled; UTC session."
            features_ok = evidence.run("MySQL server features", server_features)
            def migration():
                config = Config(str(BACKEND / "alembic.ini"))
                # Path is explicit; prevents an unexpected external migration tree.
                config.set_main_option("script_location", str(BACKEND / "alembic"))
                heads = set(ScriptDirectory.from_config(config).get_heads())
                current = set(MigrationContext.configure(connection).get_current_heads())
                require(bool(heads) and current == heads,
                        "Database migration revision does not match the source migration head(s). Review alembic current/heads; do not migrate blindly.")
                return "Database is at all source migration heads."
            migration_ok = evidence.run("Alembic revision", migration)
            def tables():
                inspector = inspect(connection)
                missing = sorted(EXPECTED_TABLES - set(inspector.get_table_names()))
                require(not missing, "Missing tables: " + ", ".join(missing))
                return "All 10 application tables are present."
            tables_ok = evidence.run("Required tables", tables)
            if features_ok and tables_ok:
                def checks():
                    rows = connection.execute(text("""
                        SELECT CONSTRAINT_NAME, ENFORCED
                        FROM information_schema.TABLE_CONSTRAINTS
                        WHERE CONSTRAINT_SCHEMA=DATABASE() AND CONSTRAINT_TYPE='CHECK'
                    """)).all()
                    enforced = {name for name, value in rows if str(value).upper() == "YES"}
                    missing = EXPECTED_CHECKS - enforced
                    require(not missing, f"{len(missing)} expected named CHECK constraints are missing or not enforced.")
                    return "All 8 expected named CHECK constraints are enforced."
                evidence.run("CHECK constraint enforcement", checks)
                for label, query in INTEGRITY_QUERIES.items():
                    def count_violations(q=query):
                        total = int(connection.execute(text(q)).scalar_one())
                        require(total == 0, f"{total} anomaly group(s) or row(s); investigate using authorized local tools.")
                        return "0 detected anomalies."
                    evidence.run("Data integrity: " + label, count_violations)
            else:
                evidence.add("Database integrity queries", "SKIP", "Required server/table validation did not pass.")
            return features_ok and migration_ok and tables_ok
    except Exception as exc:
        evidence.add("Database verification", "FAIL", f"{type(exc).__name__}; cannot complete read-only database checks.")
        return False


def verify_api(evidence, settings, *, live=False):
    from fastapi.testclient import TestClient
    from app.main import create_app
    prefix = str(settings.API_V1_PREFIX).rstrip("/")
    week = date.today() - timedelta(days=date.today().weekday())
    params = {"from_week": week.isoformat(), "to_week": week.isoformat()}
    def health_and_ready():
        with TestClient(create_app()) as client:
            health = client.get(prefix + "/health")
            ready = client.get(prefix + "/ready")
            require(health.status_code == 200 and health.json().get("status") == "healthy",
                    "Health endpoint did not return the expected healthy result.")
            require(ready.status_code == 200 and ready.json().get("database") == "connected",
                    "Readiness endpoint did not return a connected database result.")
            require(str(health.json().get("version")) == str(settings.APP_VERSION),
                    "Health endpoint reported an unexpected application version.")
        return "Real FastAPI application with configured local database returned healthy/connected."
    evidence.run("In-process health and readiness", health_and_ready)
    def unauthorized():
        with TestClient(create_app()) as client:
            for route in PROTECTED_ROUTES:
                response = client.get(prefix + route,
                                      params=params if route.startswith("/reports/") else None)
                require(response.status_code == 401, "Unauthenticated access did not return 401 for " + route)
                require(response.headers.get("Cache-Control") == "no-store",
                        "Protected response is missing no-store for " + route)
                require(response.headers.get("WWW-Authenticate", "").lower() == "bearer",
                        "Unauthorized response does not advertise Bearer authentication for " + route)
        return f"All {len(PROTECTED_ROUTES)} protected endpoints rejected anonymous requests."
    evidence.run("Anonymous API access denied", unauthorized)
    def csrf():
        with TestClient(create_app()) as client:
            response = client.post(prefix + "/auth/refresh")
            require(response.status_code == 401, "Refresh without a cookie was not denied.")
            invalid = client.post(prefix + "/auth/refresh", headers={"Origin": "https://untrusted.invalid"})
            require(invalid.status_code == 403, "Untrusted refresh origin was not denied.")
        return "Missing refresh cookie and untrusted origin both denied."
    evidence.run("Refresh negative probes", csrf)
    def cors():
        headers = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                   "Access-Control-Request-Headers": "content-type,x-csrf-token"}
        with TestClient(create_app()) as client:
            trusted = client.options(prefix + "/auth/login", headers=headers)
            require(trusted.status_code == 200 and
                    trusted.headers.get("Access-Control-Allow-Origin") == headers["Origin"] and
                    trusted.headers.get("Access-Control-Allow-Credentials") == "true",
                    "Trusted credentialed preflight did not succeed.")
            untrusted = client.options(prefix + "/auth/login",
                                       headers={**headers, "Origin": "https://untrusted.invalid"})
            require(untrusted.status_code == 400 and "Access-Control-Allow-Origin" not in untrusted.headers,
                    "Untrusted origin was not rejected.")
        return "Trusted credentialed CORS preflight accepted; untrusted preflight rejected."
    evidence.run("CORS preflight", cors)
    if live:
        from urllib.request import build_opener, ProxyHandler
        opener = build_opener(ProxyHandler({}))
        def live_probes():
            # Fixed loopback endpoint; sends no credentials and modifies no records.
            for route, key, expected in (
                ("/health", "status", "healthy"), ("/ready", "database", "connected")
            ):
                with opener.open("http://localhost:8000" + prefix + route, timeout=8) as response:
                    body = json.load(response)
                    require(response.status == 200 and body.get(key) == expected,
                            "Running local server did not return expected result for " + route)
                    if route == "/health":
                        require(str(body.get("version")) == str(settings.APP_VERSION),
                                "Live server version differs from configured version; restart Uvicorn.")
            return "Running localhost:8000 service returned healthy and connected."
        evidence.run("Live local HTTP probes", live_probes)
    else:
        evidence.add("Live HTTP probes", "SKIP", "Use --live while local Uvicorn is running; in-process probes were performed.")


def verify_build(evidence, settings=None, engine=None):
    def dist():
        index = FRONTEND / "dist" / "index.html"
        assets = FRONTEND / "dist" / "assets"
        require(index.is_file() and index.stat().st_size > 0, "Missing dist/index.html. Run npm run build.")
        scripts = list(assets.rglob("*.js"))
        styles = list(assets.rglob("*.css"))
        require(bool(scripts) and bool(styles) and all(p.stat().st_size > 0 for p in scripts + styles),
                "Built JavaScript/CSS assets are missing.")
        markup = index.read_text(encoding="utf-8")
        require(bool(re.search(r'<script\b[^>]*src=["\'][^"\']+\.js["\']', markup)),
                "Built HTML does not reference Javascript.")
        # Read bytes locally; detect exact meaningful secret values, not general leakage.
        secrets = []
        if settings is not None and engine is not None:
            secrets = [settings.JWT_SECRET_KEY.get_secret_value(), engine.url.password or ""]
        searchable = [s.encode("utf-8") for s in secrets if len(s) >= 12]
        for file in [index, *scripts, *styles]:
            content = file.read_bytes()
            require(not any(secret in content for secret in searchable),
                    "An exact configured secret appears in built assets. Do not publish; investigate and rotate.")
        return f"Built HTML + {len(scripts)} JS asset(s) + {len(styles)} CSS asset(s); no exact long configured secret found."
    evidence.run("Frontend production artifact", dist)


def run_full(evidence, *, database_allowed):
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
    env = dict(os.environ)
    env.pop("RUN_DB_TESTS", None)
    env.pop("RUN_API_DB_TESTS", None)
    def test_suite(args, minimum, base_env, cwd=BACKEND, vitest=False):
        code, output = command(args, cwd, base_env)
        count = passed_count(output, vitest=vitest)
        require(code == 0 and count >= minimum,
                f"Suite failed or fewer than {minimum} pass results detected (exit {code}, count {count}). Run the corresponding command manually to inspect details.")
        return f"{count} passed (minimum expected {minimum})."
    if database_allowed:
        evidence.run("Full backend regression", lambda: test_suite(
            [sys.executable, "-m", "pytest", "-q"], 109, env))
        evidence.run("MySQL database integration", lambda: test_suite(
            [sys.executable, "-m", "pytest", "tests/test_phase2_database.py", "-q"],
            31, {**env, "RUN_DB_TESTS": "1"}))
        evidence.run("MySQL API/report integration", lambda: test_suite(
            [sys.executable, "-m", "pytest", "tests/test_phase3_api.py", "tests/test_phase5_reports.py", "-q"],
            65, {**env, "RUN_API_DB_TESTS": "1"}))
    else:
        evidence.add("Full backend and MySQL suites", "SKIP", "Local target/database preflight failed; no database test scripts run.")
    def pip_check():
        code, _ = command([sys.executable, "-m", "pip", "check"], BACKEND, env)
        require(code == 0, "Installed Python dependency compatibility check failed.")
        return "pip check passed."
    evidence.run("Python dependency compatibility", pip_check)
    if not npm:
        evidence.add("Frontend full verification", "FAIL", "npm not found in PATH.")
        return
    def npm_step(name):
        code, _ = command([npm, "run", name], FRONTEND, env)
        require(code == 0, f"npm run {name} failed; run manually for details.")
        return f"npm run {name} passed."
    evidence.run("Frontend ESLint", lambda: npm_step("lint"))
    evidence.run("Frontend Vitest", lambda: test_suite([npm, "test"], 95, env, FRONTEND, True))
    evidence.run("Frontend production build", lambda: npm_step("build"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Rerun regression suites and build (local MySQL only).")
    parser.add_argument("--live", action="store_true", help="Also probe running backend at http://localhost:8000.")
    parser.add_argument("--expected-version", help="Require exact backend/frontend release version, e.g. 1.0.0.")
    parser.add_argument("--report", type=Path, help="Fresh JSON evidence filename. Defaults to .release/verification-UTC.json.")
    options = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report = (options.report or ROOT / ".release" / f"verification-{stamp}.json").resolve()
    if report.exists():
        parser.error("Evidence report already exists; choose a fresh path.")
    print("\nTIMESHEET MANAGEMENT - LOCAL RELEASE VERIFICATION\n")
    evidence = Evidence()
    settings = engine = frontend_version = None
    local_ok = db_ok = False
    if evidence.run("Project layout", check_project_files):
        try:
            frontend_version = read_frontend_version()
            evidence.add("Frontend manifest and lock", "PASS", f"Matching version {frontend_version}.")
        except CheckError as exc:
            evidence.add("Frontend manifest and lock", "FAIL", str(exc))
        except Exception as exc:
            evidence.add("Frontend manifest and lock", "FAIL", type(exc).__name__)
        evidence.run("Runtime tools", check_runtime_tools)
        evidence.run("Frontend public environment", check_frontend_env)
        try:
            git_checks(evidence)
        except Exception as exc:
            evidence.add("Git hygiene", "WARN", f"{type(exc).__name__}; review Git status and ignore rules manually.")
        try:
            settings, engine = load_backend()
        except Exception as exc:
            evidence.add("Backend settings", "FAIL", f"{type(exc).__name__}; activate backend virtual environment and verify settings locally.")
        if settings is not None and engine is not None:
            local_ok = evidence.run("Local database safety guard", lambda: check_local_target(settings, engine))
            if local_ok:
                try:
                    check_config(evidence, settings, engine, frontend_version, options.expected_version)
                    db_ok = verify_database(evidence, settings, engine)
                    if db_ok:
                        verify_api(evidence, settings, live=options.live)
                except Exception as exc:
                    evidence.add("Backend verification", "FAIL", f"{type(exc).__name__}; check local configuration.")
            else:
                evidence.add("Database and API probes", "SKIP", "Local target did not pass the safety guard.")
        if options.full:
            run_full(evidence, database_allowed=local_ok and db_ok and not evidence.failed())
        else:
            evidence.add("Regression suites", "SKIP", "Reported Phase 5 passes are not re-executed in read-only mode. Use --full for fresh regression evidence.")
        verify_build(evidence, settings, engine)
    evidence.write(report, options.full, options.live, options.expected_version)
    return 1 if evidence.failed() else 0


if __name__ == "__main__":
    raise SystemExit(main())
