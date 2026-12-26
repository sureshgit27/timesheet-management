"""Short-lived, pseudonymous shared auth rate-limit buckets."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, MYSQL_OPTIONS


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"
    __table_args__ = (
        CheckConstraint("attempts >= 1", name="positive_attempts"),
        Index("ix_auth_rate_limits_expires_at", "expires_at"),
        MYSQL_OPTIONS,
    )

    bucket_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
