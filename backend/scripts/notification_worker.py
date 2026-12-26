"""Run a separate notification email worker. Default invocation is read-only."""
import argparse
from collections import Counter
import time

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.notification_policy import notification_policy, validate_notifications
from app.db.session import SessionLocal
from app.models import NotificationEmailJob
from app.services.notification_worker import process_one, retry_failed


def show_status():
    with SessionLocal() as db:
        rows = db.execute(select(NotificationEmailJob.delivery_mode, NotificationEmailJob.status, func.count())
                          .group_by(NotificationEmailJob.delivery_mode, NotificationEmailJob.status)).all()
    print("Email jobs by delivery mode and status:")
    for mode, status, count in rows:
        print(f"  {mode}: {status} = {count}")
    if not rows:
        print("  No email jobs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--once", action="store_true", help="Process due jobs up to --max-jobs")
    action.add_argument("--run", action="store_true", help="Poll continuously until Ctrl+C")
    action.add_argument("--retry-job", type=int, help="Requeue exactly one failed job in the configured mode")
    parser.add_argument("--max-jobs", type=int, default=100)
    parser.add_argument("--interval", type=float, default=5)
    args = parser.parse_args()
    if not 1 <= args.max_jobs <= 1000 or not 1 <= args.interval <= 60:
        parser.error("Invalid max-jobs or interval")
    if args.retry_job is not None and args.retry_job <= 0:
        parser.error("Invalid job id")
    if not args.once and not args.run and args.retry_job is None:
        show_status()
        return
    validate_notifications()
    if notification_policy.delivery == "disabled":
        parser.error("Set NOTIFICATION_DELIVERY to local or smtp before starting a delivery worker")
    if args.retry_job is not None:
        with SessionLocal() as db:
            retried = retry_failed(db, args.retry_job, notification_policy)
        if not retried:
            raise SystemExit("No failed job with that ID in the configured delivery mode.")
        print(f"Requeued job {args.retry_job}; run worker to deliver.")
        return
    print(f"Notification worker mode: {notification_policy.delivery}")
    results = Counter()
    try:
        while True:
            for _ in range(args.max_jobs):
                try:
                    status = process_one()
                except SQLAlchemyError:
                    # A claim left processing will be reclaimed after its lease.
                    # Do not print database parameters or connection details.
                    print("Notification queue database operation failed.")
                    if args.once:
                        raise SystemExit(1) from None
                    break
                if status == "idle":
                    break
                results[status] += 1
            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    print("Worker results:", dict(results))


if __name__ == "__main__":
    main()
