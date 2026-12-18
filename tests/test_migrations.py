
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect, text

import pytest

from app import create_app
from app.extensions import db
from app.config import TestingConfig


EXPECTED_TABLES = {
    "users",
    "server_sessions",
    "categories",
    "tickets",
    "ticket_history",
    "assignment_history",
    "comments",
    "notifications",
    "audit_logs",
    "resolutions",
    "resolution_responses",
    "status_history",
    "attachments",
    "ticket_access_revocations",
}

BASE_TABLES = {
    "alembic_version",
    "users",
    "server_sessions",
}

@pytest.fixture
def migration_app(tmp_path):
    """Create an isolated application using a temporary SQLite database."""

    db_file = tmp_path / "migration_test.db"

    class MigrationTestConfig(TestingConfig):
        SECRET_KEY = "migration-test-secret"
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"

    app = create_app(MigrationTestConfig)

    yield app

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def assert_migrated_to_head():
    """Verify the complete schema and current Alembic revision."""

    inspector = inspect(db.engine)

    actual_tables = set(inspector.get_table_names())

    assert EXPECTED_TABLES.issubset(actual_tables)

    revision = db.session.execute(
        text("SELECT version_num FROM alembic_version")
    ).scalar_one()

    assert revision == "d7f3a9c2e1b4"

    notification_columns = {
        column["name"]
        for column in inspect(db.engine).get_columns("notifications")
    }
    assert {"notification_type", "read_at"}.issubset(notification_columns)

    notification_indexes = {
        index["name"]
        for index in inspect(db.engine).get_indexes("notifications")
    }
    assert {
        "ix_notifications_user_id",
        "ix_notifications_user_is_read",
    }.issubset(notification_indexes)

    expected_categories = {
        "Hardware",
        "Software",
        "Network and Connectivity",
        "Accounts and Access",
        "Email and Collaboration",
        "Printers and Peripherals",
        "Security and Malware",
        "Other",
    }

    actual_categories = set(
        db.session.execute(
            text("SELECT name FROM categories")
        ).scalars()
    )

    assert expected_categories.issubset(actual_categories)

    category_index = db.session.execute(
        text(
            """
            SELECT sql
            FROM sqlite_master
            WHERE type = 'index'
            AND name = 'uq_categories_name_lower'
            AND tbl_name = 'categories'
            """
        )
    ).scalar_one_or_none()

    assert category_index is not None
    assert "lower(name)" in category_index.lower()

    ticket_columns = {
        column["name"]: column
        for column in inspect(db.engine).get_columns("tickets")
    }

    assert ticket_columns["category"]["type"].length == 80

    with db.engine.connect() as connection:
        foreign_keys = connection.exec_driver_sql(
            "PRAGMA foreign_keys"
        ).scalar_one()

    assert foreign_keys == 1


def test_fresh_database_migrates_to_head(migration_app):
    """A completely empty database should migrate to the latest revision."""

    with migration_app.app_context():
        upgrade(revision="head")

        assert_migrated_to_head()


def test_existing_database_migrates_to_head_and_preserves_data(
    migration_app,
):
    """An existing installation should retain its security data."""

    with migration_app.app_context():

        # Build the existing installation at the original base revision.
        upgrade(revision="f1d4b64f0dc3")

        created_at = "2026-01-01 10:00:00"
        last_activity_at = "2026-01-01 10:10:00"
        expires_at = "2026-01-01 10:40:00"

        # Insert representative existing user data.
        with db.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO users (
                        id,
                        full_name,
                        email,
                        password_hash,
                        role,
                        is_active,
                        failed_login_count,
                        created_at,
                        updated_at
                    )
                    VALUES (
                        1,
                        'Migration Test User',
                        'migration@test.local',
                        'test-password-hash',
                        'USER',
                        1,
                        0,
                        :created_at,
                        :updated_at
                    )
                    """
                ),
                {
                    "created_at": created_at,
                    "updated_at": created_at,
                },
            )

            connection.execute(
                text(
                    """
                    INSERT INTO server_sessions (
                        id,
                        user_id,
                        session_token_hash,
                        created_at,
                        last_activity_at,
                        expires_at
                    )
                    VALUES (
                        1,
                        1,
                        'test-session-token-hash',
                        :created_at,
                        :last_activity_at,
                        :expires_at
                    )
                    """
                ),
                {
                    "created_at": created_at,
                    "last_activity_at": last_activity_at,
                    "expires_at": expires_at,
                },
            )

        # Upgrade the existing installation to the latest revision.
        upgrade(revision="head")

        assert_migrated_to_head()

        # Verify that the original user still exists.
        user = db.session.execute(
            text(
                """
                SELECT id, email, role
                FROM users
                WHERE id = 1
                """
            )
        ).one()

        assert user.id == 1
        assert user.email == "migration@test.local"
        assert user.role == "USER"

        # Verify that the original server session still exists.
        session = db.session.execute(
            text(
                """
                SELECT user_id, session_token_hash
                FROM server_sessions
                WHERE id = 1
                """
            )
        ).one()

        assert session.user_id == 1
        assert session.session_token_hash == "test-session-token-hash"


def test_category_downgrade_rejects_oversized_ticket_category(
    migration_app,
):
    """Downgrade must not shrink the category column when data exceeds 60."""

    with migration_app.app_context():
        upgrade(revision="head")

        oversized_category = "A" * 61

        with db.engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO users (
                        id, full_name, email, password_hash, role,
                        is_active, failed_login_count,
                        created_at, updated_at
                    )
                    VALUES (
                        1, 'Migration Test User',
                        'migration@test.local', 'test-password-hash',
                        'USER', 1, 0,
                        '2026-01-01 10:00:00',
                        '2026-01-01 10:00:00'
                    )
                """)
            )

            connection.execute(
                text("""
                    INSERT INTO tickets (
                        id, ticket_reference, title, description,
                        category, priority, status, created_by,
                        assigned_to, resolution, created_at, updated_at,
                        resolved_at, closed_at
                    )
                    VALUES (
                        1, 'MIG-000001', 'Migration test ticket',
                        'Testing category downgrade protection.',
                        :category, 'MEDIUM', 'OPEN', 1,
                        NULL, NULL,
                        '2026-01-01 10:00:00',
                        '2026-01-01 10:00:00',
                        NULL, NULL
                    )
                """),
                {"category": oversized_category},
            )

        # First reverse the audit migration independently.
        downgrade(revision="8a92c4f17b30")

        # The category migration must refuse to shrink the column.
        with pytest.raises(SystemExit) as exc_info:
            downgrade(revision="37925e2cb07e")

        assert exc_info.value.code == 1

        with db.engine.connect() as connection:
            stored_category = connection.execute(
                text("""
                    SELECT category
                    FROM tickets
                    WHERE id = 1
                """)
            ).scalar_one()

            current_revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()

        assert stored_category == oversized_category
        assert current_revision == "8a92c4f17b30"

        with db.engine.connect() as connection:
            category_index = connection.execute(
                text("""
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'index'
                    AND name = 'uq_categories_name_lower'
                """)
            ).scalar_one_or_none()

        assert category_index == "uq_categories_name_lower"


def test_latest_migration_can_be_downgraded_and_reapplied(
    migration_app,
):
    """Revision 379 can be reversed and safely reapplied."""

    with migration_app.app_context():
        # First migrate to the latest revision.
        upgrade(revision="head")

        assert_migrated_to_head()

        # Reverse only revision 379.
        downgrade(revision="35327aa3e6fe")

        category_index = db.session.execute(
            text(
                """
                SELECT sql
                FROM sqlite_master
                WHERE type = 'index'
                AND name = 'uq_categories_name_lower'
                AND tbl_name = 'categories'
                """
            )
        ).scalar_one_or_none()

        assert category_index is None

        inspector = inspect(db.engine)

        ticket_columns_after_downgrade = {
            column["name"]: column
            for column in inspector.get_columns("tickets")
        }

        assert ticket_columns_after_downgrade["category"]["type"].length == 60

        # Seeded categories must survive downgrade.
        assert db.session.execute(
            text("SELECT COUNT(*) FROM categories")
        ).scalar_one() >= 8

        inspector = inspect(db.engine)

        actual_tables = set(inspector.get_table_names())

        # The three tables introduced by revision 379 must be removed.
        assert "status_history" not in actual_tables
        assert "attachments" not in actual_tables
        assert "ticket_access_revocations" not in actual_tables

        # The original tables must remain.
        assert {
            "users",
            "server_sessions",
            "categories",
            "tickets",
        }.issubset(actual_tables)

        # Archive-related columns and category_id must be removed.
        ticket_columns = {
            column["name"]
            for column in inspector.get_columns("tickets")
        }

        assert "category_id" not in ticket_columns
        assert "is_archived" not in ticket_columns
        assert "archived_at" not in ticket_columns
        assert "archived_by" not in ticket_columns
        assert "archive_reason" not in ticket_columns

        revision = db.session.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()

        assert revision == "35327aa3e6fe"

        # Reapply revision 379.
        upgrade(revision="head")

        assert_migrated_to_head()


def test_complete_migration_chain_can_be_reversed_and_reapplied(
    migration_app,
):

    """The full migration chain preserves original security data."""

    with migration_app.app_context():
        # Build the original installation.
        upgrade(revision="f1d4b64f0dc3")

        created_at = "2026-01-01 10:00:00"
        last_activity_at = "2026-01-01 10:10:00"
        expires_at = "2026-01-01 10:40:00"

        with db.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO users (
                        id,
                        full_name,
                        email,
                        password_hash,
                        role,
                        is_active,
                        failed_login_count,
                        created_at,
                        updated_at
                    )
                    VALUES (
                        1,
                        'Migration Test User',
                        'reversal@test.local',
                        'test-password-hash',
                        'USER',
                        1,
                        0,
                        :created_at,
                        :updated_at
                    )
                    """
                ),
                {
                    "created_at": created_at,
                    "updated_at": created_at,
                },
            )

            connection.execute(
                text(
                    """
                    INSERT INTO server_sessions (
                        id,
                        user_id,
                        session_token_hash,
                        created_at,
                        last_activity_at,
                        expires_at
                    )
                    VALUES (
                        1,
                        1,
                        'reversal-session-token-hash',
                        :created_at,
                        :last_activity_at,
                        :expires_at
                    )
                    """
                ),
                {
                    "created_at": created_at,
                    "last_activity_at": last_activity_at,
                    "expires_at": expires_at,
                },
            )

        # Apply the complete migration chain.
        upgrade(revision="head")

        assert_migrated_to_head()

        # Reverse all migrations after the original security schema.
        downgrade(revision="f1d4b64f0dc3")

        inspector = inspect(db.engine)

        actual_tables = set(inspector.get_table_names())

        assert actual_tables == BASE_TABLES

        revision = db.session.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()

        assert revision == "f1d4b64f0dc3"

        # Confirm the original security data survived the downgrade.
        with db.engine.connect() as connection:
            user = connection.execute(
                text(
                    """
                    SELECT id, email
                    FROM users
                    WHERE id = 1
                    """
                )
            ).one()

            session = connection.execute(
                text(
                    """
                    SELECT user_id, session_token_hash
                    FROM server_sessions
                    WHERE id = 1
                    """
                )
            ).one()

        assert user.id == 1
        assert user.email == "reversal@test.local"

        assert session.user_id == 1
        assert session.session_token_hash == (
            "reversal-session-token-hash"
        )

        # Reapply the complete migration chain.
        upgrade(revision="head")

        assert_migrated_to_head()