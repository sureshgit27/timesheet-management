"""Add shared auth throttle buckets without modifying existing business rows.

Revision ID: 0003_auth_throttle
Revises: 0002_advanced_reporting
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_auth_throttle"
down_revision = "0002_advanced_reporting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_rate_limits",
        sa.Column("bucket_key", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("bucket_key", name=op.f("pk_auth_rate_limits")),
        sa.CheckConstraint("attempts >= 1", name=op.f("ck_auth_rate_limits_positive_attempts")),
        mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci",
    )
    op.create_index("ix_auth_rate_limits_expires_at", "auth_rate_limits", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_auth_rate_limits_expires_at", table_name="auth_rate_limits")
    op.drop_table("auth_rate_limits")
