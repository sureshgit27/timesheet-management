"""One-time initial admin creation; prompts without echoing credentials."""
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User, UserRole
from app.schemas.user import AdminUserCreate
from app.services.common import audit


def main() -> None:
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.role == UserRole.ADMIN).limit(1)):
            raise SystemExit("An administrator already exists. Use the application to manage users.")
        full_name = input("Administrator full name: ")
        email = input("Administrator email: ")
        password = getpass("Administrator password (12+ characters): ")
        if password != getpass("Confirm password: "):
            raise SystemExit("Passwords do not match.")
        try:
            payload = AdminUserCreate(full_name=full_name, email=email, password=password, role=UserRole.ADMIN)
        except ValidationError as exc:
            for error in exc.errors():
                print("Invalid", ".".join(map(str, error["loc"])), error["msg"])
            raise SystemExit(1) from None
        user = User(
            full_name=payload.full_name, email=payload.email,
            password_hash=hash_password(payload.password.get_secret_value()),
            role=UserRole.ADMIN, is_active=True,
        )
        db.add(user)
        try:
            db.flush()
            audit(db, user.id, "admin.bootstrapped", "user", user.id)
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise SystemExit("Cannot create administrator; check schema and email uniqueness.") from None
        print(f"Administrator created: {user.email} (ID {user.id})")


if __name__ == "__main__":
    main()
