"""manage ticket categories

Revision ID: 8a92c4f17b30
Revises: 37925e2cb07e
"""

from alembic import op
import sqlalchemy as sa

revision = "8a92c4f17b30"
down_revision = "37925e2cb07e"
branch_labels = None
depends_on = None


CATEGORY_NAMES = (
    "Hardware",
    "Software",
    "Network and Connectivity",
    "Accounts and Access",
    "Email and Collaboration",
    "Printers and Peripherals",
    "Security and Malware",
    "Other",
)


def upgrade():
    bind = op.get_bind()
    categories = sa.table(
        "categories",
        sa.column("name", sa.String(length=80)),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )

    existing = {
        name.lower()
        for name in bind.execute(
            sa.select(categories.c.name)
        ).scalars()
    }

    for name in CATEGORY_NAMES:
        if name.lower() not in existing:
            bind.execute(
                categories.insert().values(
                    name=name,
                    is_active=True,
                    created_at=sa.func.current_timestamp(),
                )
            )

    duplicates = bind.execute(
        sa.text(
            """
            SELECT lower(name)
            FROM categories
            GROUP BY lower(name)
            HAVING COUNT(*) > 1
            """
        )
    ).first()

    if duplicates:
        raise RuntimeError(
            "Cannot create category index: case-insensitive duplicate "
            f"category exists ({duplicates[0]}). Resolve duplicates first."
        )

    op.create_index(
        "uq_categories_name_lower",
        "categories",
        [sa.text("lower(name)")],
        unique=True,
    )

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.alter_column(
            "category",
            existing_type=sa.String(length=60),
            type_=sa.String(length=80),
            existing_nullable=False,
        )


def downgrade():
    # Validate existing data before making any schema changes.
    oversized_category = op.get_bind().execute(
        sa.text("""
            SELECT category
            FROM tickets
            WHERE length(category) > 60
            LIMIT 1
        """)
    ).scalar_one_or_none()

    if oversized_category is not None:
        raise RuntimeError(
            "Cannot downgrade ticket categories: an existing ticket "
            "category exceeds 60 characters. Resolve the oversized "
            "category values before retrying the downgrade."
        )

    # Only modify the schema after validation succeeds.
    op.drop_index(
        "uq_categories_name_lower",
        table_name="categories",
    )

    with op.batch_alter_table("tickets") as batch_op:
        batch_op.alter_column(
            "category",
            existing_type=sa.String(length=80),
            type_=sa.String(length=60),
            existing_nullable=False,
        )
