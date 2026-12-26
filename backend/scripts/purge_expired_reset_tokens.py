"""Read-only by default; purge expired password reset digests in bounded batches."""
import argparse

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.security import utc_now
from app.db.session import SessionLocal
from app.models import PasswordResetToken


def purge_expired(db: Session, cutoff, batch_size: int, max_batches: int) -> int:
    table = PasswordResetToken.__table__
    deleted = 0
    for _ in range(max_batches):
        ids = list(db.scalars(select(table.c.id).where(table.c.expires_at <= cutoff)
                              .order_by(table.c.expires_at, table.c.id).limit(batch_size)))
        if not ids:
            break
        result = db.execute(delete(table).where(table.c.id.in_(ids), table.c.expires_at <= cutoff))
        deleted += result.rowcount
        db.commit()
    return deleted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--max-batches", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000 or not 1 <= args.max_batches <= 1000:
        parser.error("Invalid batch size or maximum batches")
    cutoff = utc_now()
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(PasswordResetToken)
                          .where(PasswordResetToken.expires_at <= cutoff))
        print(f"Expired password reset tokens: {count}")
        if args.apply:
            print(f"Deleted expired reset tokens: {purge_expired(db, cutoff, args.batch_size, args.max_batches)}")
        else:
            print("Read-only check. Add --apply to delete expired tokens only.")


if __name__ == "__main__":
    main()
