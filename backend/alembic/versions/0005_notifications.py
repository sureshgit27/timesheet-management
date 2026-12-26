"""Transactional workflow notifications and email outbox.

Revision ID: 0005_notifications
Revises: 0004_password_recovery
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_notifications"
down_revision = "0004_password_recovery"
branch_labels = None
depends_on = None


def upgrade():
    id_type = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    options = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")
    op.create_table(
        "notifications",
        sa.Column("id", id_type, primary_key=True),
        sa.Column("recipient_id", id_type, nullable=False),
        sa.Column("approval_event_id", id_type, nullable=False),
        sa.Column("read_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"], name="fk_notifications_recipient_id_users", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approval_event_id"], ["approval_events.id"], name="fk_notifications_approval_event_id_approval_events", ondelete="RESTRICT"),
        sa.UniqueConstraint("recipient_id", "approval_event_id", name="uq_notifications_recipient_id_approval_event_id"),
        **options,
    )
    op.create_index("ix_notifications_recipient_id_id", "notifications", ["recipient_id", "id"])
    op.create_index("ix_notifications_recipient_read_id", "notifications", ["recipient_id", "read_at", "id"])
    op.create_table(
        "notification_email_jobs",
        sa.Column("id", id_type, primary_key=True),
        sa.Column("notification_id", id_type, nullable=False),
        sa.Column("message_key", sa.String(32), nullable=False),
        sa.Column("delivery_mode", sa.String(8), nullable=False),
        sa.Column("status", sa.String(12), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("claim_token", sa.String(32)),
        sa.Column("sent_at", sa.DateTime()),
        sa.Column("last_error", sa.String(40)),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.ForeignKeyConstraint(["notification_id"], ["notifications.id"], name="fk_notification_email_jobs_notification_id_notifications", ondelete="RESTRICT"),
        sa.UniqueConstraint("notification_id", name="uq_notification_email_jobs_notification_id"),
        sa.UniqueConstraint("message_key", name="uq_notification_email_jobs_message_key"),
        sa.CheckConstraint("delivery_mode IN ('local', 'smtp')", name=op.f("ck_notification_email_jobs_delivery_mode")),
        sa.CheckConstraint("status IN ('queued', 'processing', 'sent', 'failed', 'cancelled')", name=op.f("ck_notification_email_jobs_status")),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_notification_email_jobs_nonnegative_attempts")),
        sa.CheckConstraint("(status = 'processing' AND claim_token IS NOT NULL) OR (status <> 'processing' AND claim_token IS NULL)", name=op.f("ck_notification_email_jobs_claim_state")),
        sa.CheckConstraint("(status = 'sent' AND sent_at IS NOT NULL) OR (status <> 'sent' AND sent_at IS NULL)", name=op.f("ck_notification_email_jobs_sent_state")),
        **options,
    )
    op.create_index("ix_notification_email_jobs_due", "notification_email_jobs", ["delivery_mode", "status", "available_at", "id"])


def downgrade():
    op.drop_table("notification_email_jobs")
    op.drop_table("notifications")
