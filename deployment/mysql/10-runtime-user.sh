#!/bin/sh
# Runs only when the official MySQL entrypoint initializes a NEW volume.
set -eu
validate_secret() {
    [ "${#1}" -eq 64 ] || return 1
    case "$1" in *[!0123456789abcdef]*) return 1;; esac
}
if ! validate_secret "$MYSQL_ROOT_PASSWORD" || ! validate_secret "$MYSQL_PASSWORD" || ! validate_secret "$TS_APP_DB_PASSWORD"; then
    echo "Database setup requires 64-character lowercase hex credentials." >&2
    exit 1
fi
if [ "$MYSQL_ROOT_PASSWORD" = "$MYSQL_PASSWORD" ] || [ "$MYSQL_ROOT_PASSWORD" = "$TS_APP_DB_PASSWORD" ] || [ "$MYSQL_PASSWORD" = "$TS_APP_DB_PASSWORD" ]; then
    echo "Database accounts require distinct credentials." >&2
    exit 1
fi
[ "$MYSQL_DATABASE" = timesheet_db ] && [ "$MYSQL_USER" = timesheet_migrate ] || exit 1
umask 077
cfg=$(mktemp)
trap 'rm -f "$cfg"' 0
printf '[client]\nuser=root\npassword=%s\nprotocol=socket\n' "$MYSQL_ROOT_PASSWORD" > "$cfg"
if ! mysql --defaults-extra-file="$cfg" --database=timesheet_db >/dev/null 2>&1 <<SQL
CREATE USER 'timesheet_app'@'%' IDENTIFIED BY '$TS_APP_DB_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE, EXECUTE, SHOW VIEW ON timesheet_db.* TO 'timesheet_app'@'%';
SQL
then
    echo "Runtime database account initialization failed. Check the new volume setup." >&2
    exit 1
fi
echo "Runtime database account initialized."
