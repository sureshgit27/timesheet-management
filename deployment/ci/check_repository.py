"""Fail CI for missing deployment prerequisites or tracked private/generated files."""
from __future__ import annotations

from pathlib import Path, PurePosixPath
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]

REQUIRED = (
    "backend/requirements.txt",
    "backend/alembic.ini",
    "backend/app/core/config.py",
    "backend/alembic/versions/0005_notifications.py",
    "backend/tests/test_phase2_database.py",
    "backend/tests/test_phase3_api.py",
    "backend/tests/test_phase5_reports.py",
    "backend/tests/test_phase6_reporting.py",
    "backend/tests/test_phase72_security.py",
    "backend/tests/test_phase73_account.py",
    "backend/tests/test_phase74_notifications.py",
    "frontend/package.json", "frontend/package-lock.json",
    "backend/Dockerfile", "backend/.dockerignore",
    "frontend/Dockerfile", "frontend/.dockerignore",
    "deployment/mysql/Dockerfile", "deployment/mysql/10-runtime-user.sh",
    "compose.yaml", "compose.production.yaml", "deployment/init_env.py",
    "deployment/backup/mysql_backup.py", "deployment/backup/Register-BackupTask.ps1",
    "deployment/tests/test_phase76_backup.py", "scripts/test_verify_release.py",
)
PRIVATE_IGNORES = (
    ".env.docker", ".env.docker.production", ".env.docker.production.mail",
    "backend/.env", "frontend/.env",
)


def sensitive_path(path: str) -> bool:
    parts = PurePosixPath(path.lower().replace("\\", "/")).parts
    if not parts:
        return False
    name = parts[-1]
    if name == ".env" or name.startswith(".env."):
        return not name.endswith((".example", ".sample", ".template"))
    if any(part in {".venv", "venv", "__pycache__", "node_modules", ".pytest_cache", "dist", "timesheet-backups"}
           for part in parts):
        return True
    return name.endswith((".pyc", ".pyo", ".pem", ".key", ".pfx", ".p12",
                          ".sql.gz", ".dump", ".sqlite", ".sqlite3", ".db", ".eml"))


def tracked_paths(root: Path) -> list[str]:
    raw = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z"])
    return [x.decode("utf-8", errors="surrogateescape") for x in raw.split(b"\0") if x]


def check(root: Path) -> list[str]:
    errors = []
    tracked = set(tracked_paths(root))
    for name in sorted(tracked):
        if sensitive_path(name):
            errors.append(f"Private or generated file tracked: {name}")
    for name in REQUIRED:
        if name not in tracked or not (root / name).is_file():
            errors.append(f"Required file is missing from checkout: {name}")
    for name in PRIVATE_IGNORES:
        result = subprocess.run(["git", "-C", str(root), "check-ignore", "--quiet", "--", name],
                                check=False)
        if result.returncode:
            errors.append(f"Private path must be ignored by Git: {name}")
    for folder in ("backend", "frontend"):
        path = root / folder / ".dockerignore"
        if path.is_file():
            rules = set(path.read_text(encoding="utf-8-sig").splitlines())
            if not {".env", ".env.*"} <= rules:
                errors.append(f"Required Docker secret exclusions missing: {folder}/.dockerignore")
    return errors


def main() -> int:
    try:
        failures = check(ROOT)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        print("Repository verification could not complete.", file=sys.stderr)
        return 1
    for failure in failures:
        print(failure, file=sys.stderr)
    if failures:
        return 1
    print("Tracked file, ignore rule and deployment prerequisite checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
