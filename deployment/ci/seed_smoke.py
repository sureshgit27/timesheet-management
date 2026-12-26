"""Stdin into CI's disposable API container only; add a synthetic administrator."""
import os

from sqlalchemy import func, select
from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User, UserRole

if (os.getenv("TIMESHEET_CI_SMOKE") != "1" or settings.APP_ENV != "development"
        or settings.DB_HOST != "db" or settings.DB_NAME != "timesheet_db"):
    raise SystemExit("This fixture is for the disposable CI Compose stack only.")

with SessionLocal() as db:
    if db.scalar(select(func.count(User.id))) != 0:
        raise SystemExit("Refusing to seed a database that already contains users.")
    db.add(User(full_name="CI Smoke Administrator", email="ci-smoke@example.com",
                password_hash=hash_password("CI-only-Disposable-Password-7.7"),
                role=UserRole.ADMIN, is_active=True))
    db.commit()
print("Synthetic CI administrator created.")
