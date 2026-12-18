"""complete 13-table schema and archive fields

Revision ID: 37925e2cb07e
Revises: 35327aa3e6fe
"""
from alembic import op
import sqlalchemy as sa

revision = "37925e2cb07e"
down_revision = "35327aa3e6fe"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "status_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("changed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_status_history_ticket_id",
        "status_history",
        ["ticket_id"],
        unique=False,
    )
    op.create_table(
        "attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_attachments_ticket_id",
        "attachments",
        ["ticket_id"],
        unique=False,
    )
    op.create_table(
        "ticket_access_revocations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("revoked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ticket_access_revocations_ticket_id",
        "ticket_access_revocations",
        ["ticket_id"],
        unique=False,
    )
    op.create_index(
        "ix_ticket_access_revocations_user_id",
        "ticket_access_revocations",
        ["user_id"],
        unique=False,
    )
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "category_id",
                sa.Integer(),
                sa.ForeignKey(
                    "categories.id",
                    name="fk_tickets_category_id_categories",
                ),
                nullable=True,
            )
        )
        batch_op.add_column(sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column(
                "archived_by",
                sa.Integer(),
                sa.ForeignKey(
                    "users.id",
                    name="fk_tickets_archived_by_users",
                ),
                nullable=True,
            )
        )
        batch_op.add_column(sa.Column("archive_reason", sa.Text(), nullable=True))



def downgrade():
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.drop_column("archive_reason")
        batch_op.drop_column("archived_by")
        batch_op.drop_column("archived_at")
        batch_op.drop_column("is_archived")
        batch_op.drop_column("category_id")

    op.drop_table("ticket_access_revocations")
    op.drop_table("attachments")
    op.drop_table("status_history")
