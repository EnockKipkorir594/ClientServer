"""extend audit logs with structured event data

Revision ID: c4e81b7a2d90
Revises: 8a92c4f17b30
"""

from alembic import op
import sqlalchemy as sa


revision = "c4e81b7a2d90"
down_revision = "8a92c4f17b30"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "actor_type",
                sa.String(length=20),
                nullable=False,
                server_default="USER",
            )
        )
        batch_op.add_column(
            sa.Column("old_values", sa.JSON(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("new_values", sa.JSON(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("reason", sa.Text(), nullable=True)
        )

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column(
            "actor_type",
            existing_type=sa.String(length=20),
            server_default=None,
            existing_nullable=False,
        )

    op.create_index(
        "ix_audit_logs_created_at",
        "audit_logs",
        ["created_at"],
    )
    op.create_index(
        "ix_audit_logs_action",
        "audit_logs",
        ["action"],
    )
    op.create_index(
        "ix_audit_logs_actor_id",
        "audit_logs",
        ["actor_id"],
    )
    op.create_index(
        "ix_audit_logs_target",
        "audit_logs",
        ["target_type", "target_id"],
    )


def downgrade():
    op.drop_index("ix_audit_logs_target", table_name="audit_logs")
    op.drop_index("ix_audit_logs_actor_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.drop_column("reason")
        batch_op.drop_column("new_values")
        batch_op.drop_column("old_values")
        batch_op.drop_column("actor_type")
