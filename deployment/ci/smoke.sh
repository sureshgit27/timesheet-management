#!/usr/bin/env bash
# This script must never run against the user's workstation or self-hosted runner.
set -euo pipefail
if [[ "${GITHUB_ACTIONS:-}" != true || "${RUNNER_ENVIRONMENT:-}" != github-hosted || -z "${RUNNER_TEMP:-}" ]]; then
    echo "This isolated smoke script is intended only for a GitHub-hosted Actions runner." >&2
    exit 1
fi
if [[ -e .env.docker || -e .env.docker.production ]]; then
    echo "Unexpected existing Docker environment; refusing to reuse it." >&2
    exit 1
fi

docker version
docker compose version
python deployment/init_env.py --mode local
docker compose --env-file .env.docker -p timesheet-lab config --quiet

# Validate the production template without starting it or contacting DNS/ACME.
python deployment/init_env.py --mode production --domain timesheet-ci.example.com
docker compose --env-file .env.docker.production -p timesheet-production \
    -f compose.yaml -f compose.production.yaml config --quiet

compose=(docker compose --env-file .env.docker -p timesheet-lab)
"${compose[@]}" up -d --build
"${compose[@]}" ps -a
"${compose[@]}" exec -T api python -m scripts.docker_checks runtime
"${compose[@]}" exec -T -e TIMESHEET_CI_SMOKE=1 api python - < deployment/ci/seed_smoke.py
python deployment/ci/http_smoke.py

# Exercise Phase 7.6 against this actual synthetic database. Files are not artifacts.
backup_dir="$RUNNER_TEMP/timesheet-ci-backups"
python deployment/backup/mysql_backup.py --backup-dir "$backup_dir" backup
python deployment/backup/mysql_backup.py --backup-dir "$backup_dir" verify --bundle latest
python deployment/backup/mysql_backup.py --backup-dir "$backup_dir" restore-drill --bundle latest | tee "$RUNNER_TEMP/restore-report.txt"
# The smoke creates a complete workflow in the disposable DB. Match actual restored counts.
grep -Fx '  users: 3' "$RUNNER_TEMP/restore-report.txt"
grep -Fx '  timesheets: 1' "$RUNNER_TEMP/restore-report.txt"
grep -Fx '  timesheet_entries: 1' "$RUNNER_TEMP/restore-report.txt"
grep -Fx '  notifications: 2' "$RUNNER_TEMP/restore-report.txt"
python deployment/backup/mysql_backup.py --backup-dir "$backup_dir" prune --older-than-days 30 --keep-last 7
# Confirm the original stack is still healthy after the restore test (no extra login).
curl --fail --silent --show-error --max-time 10 http://localhost:8080/api/v1/ready >/dev/null
echo "Docker and live backup/restore smoke checks passed."
