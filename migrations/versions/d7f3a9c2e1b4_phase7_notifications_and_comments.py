"""add notification read_at/type/indexes and comment visibility constraint

Revision ID: d7f3a9c2e1b4
Revises: c4e81b7a2d90
"""
from alembic import op
import sqlalchemy as sa


revision = "d7f3a9c2e1b4"
down_revision = "c4e81b7a2d90"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "notification_type",
                sa.String(length=40),
                nullable=False,
                server_default="GENERAL",
            )
        )
        batch_op.add_column(
            sa.Column(
                "read_at",
                sa.DateTime(timezone=True),
                nullable=True,
            )
        )
        batch_op.create_index(
            "ix_notifications_user_id",
            ["user_id"],
            unique=False,
        )
        batch_op.create_index(
            "ix_notifications_user_is_read",
            ["user_id", "is_read"],
            unique=False,
        )

    with op.batch_alter_table("comments", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_comments_visibility",
            "visibility IN ('PUBLIC', 'INTERNAL')",
        )


def downgrade():
    with op.batch_alter_table("comments", schema=None) as batch_op:
        batch_op.drop_constraint(
            "ck_comments_visibility",
            type_="check",
        )

    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.drop_index("ix_notifications_user_is_read")
        batch_op.drop_index("ix_notifications_user_id")
        batch_op.drop_column("read_at")
        batch_op.drop_column("notification_type")
