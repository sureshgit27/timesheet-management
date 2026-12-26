"""Adjust only the exact Phase 2 schema assertions for the new Phase 7.4 tables.

Preserves local MySQL 3819 handling and every other existing test change.
"""
from pathlib import Path
import os
import tempfile


def main() -> None:
    path = Path(__file__).resolve().parents[1] / "tests" / "test_phase2_database.py"
    raw = path.read_bytes()
    pairs = (
        (b'assert set(Base.metadata.tables) == MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens"}',
         b'assert set(Base.metadata.tables) == MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens", "notifications", "notification_email_jobs"}'),
        (b'assert MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens"} <= set(inspect(test_engine).get_table_names())',
         b'assert MODEL_TABLES | {"auth_rate_limits", "password_reset_tokens", "notifications", "notification_email_jobs"} <= set(inspect(test_engine).get_table_names())'),
    )
    updated = raw
    for old, new in pairs:
        if new in updated:
            continue
        if updated.count(old) != 1 or not any(line.strip() == old for line in updated.splitlines()):
            raise SystemExit("Test contract differs; adjust the two schema assertions manually. Nothing changed.")
        updated = updated.replace(old, new)
    if updated == raw:
        print("Phase 2 schema assertions already updated.")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(updated)
        temporary = file.name
    try:
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("Updated two schema assertions. Existing Phase 2 migration checks and local fixes preserved.")


if __name__ == "__main__":
    main()
