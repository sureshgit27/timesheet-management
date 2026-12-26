"""Opt-in cleanup of expired rate-limit rows, in bounded batches."""
import argparse
from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.auth_rate_limit import AuthRateLimit


def purge_expired(db: Session, cutoff: datetime, batch_size: int, max_batches: int) -> int:
    table = AuthRateLimit.__table__
    deleted = 0
    for _ in range(max_batches):
        keys = list(db.scalars(
            select(table.c.bucket_key).where(table.c.expires_at <= cutoff)
            .order_by(table.c.expires_at, table.c.bucket_key).limit(batch_size)
        ))
        if not keys:
            break
        result = db.execute(delete(table).where(
            table.c.bucket_key.in_(keys), table.c.expires_at <= cutoff
        ))
        deleted += result.rowcount
        db.commit()
    return deleted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Delete expired rows; default is read-only.")
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--max-batches", type=int, default=100)
    options = parser.parse_args()
    if not 1 <= options.batch_size <= 5000 or not 1 <= options.max_batches <= 1000:
        parser.error("Invalid batch size or maximum batches.")
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None)
    table = AuthRateLimit.__table__
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(table).where(table.c.expires_at <= cutoff))
        print(f"Expired authentication buckets: {count}")
        if not options.apply:
            print("Read-only check. Use --apply to delete expired buckets only.")
            return
        deleted = purge_expired(db, cutoff, options.batch_size, options.max_batches)
        print(f"Deleted expired authentication buckets: {deleted}")


if __name__ == "__main__":
    main()
