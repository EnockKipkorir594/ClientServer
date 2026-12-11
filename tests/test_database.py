
import pytest

from datetime import datetime, timezone
from sqlalchemy.exc import IntegrityError
from app.models import User, ServerSession
from app import create_app
from app.extensions import db


def test_database_connection_and_foreign_keys():
    app = create_app("testing")

    with app.app_context():
        with db.engine.connect() as connection:

            result = connection.exec_driver_sql("SELECT 1")

            assert result.scalar() == 1

            foreign_keys = connection.exec_driver_sql(
                "PRAGMA foreign_keys"
            )

            assert foreign_keys.scalar() == 1



def test_email_is_case_insensitive_unique(app):
    with app.app_context():
        duplicate_user = User(
            full_name="Duplicate User",
            email="ADMIN@TEST.LOCAL",
            password_hash="test_hash",
        )

        db.session.add(duplicate_user)

        with pytest.raises(IntegrityError):
            db.session.commit()

        db.session.rollback()


def test_invalid_user_role_is_rejected(app):
    with app.app_context():
        user = User(
            full_name="Invalid Role",
            email="invalid-role@test.local",
            password_hash="test_hash",
            role="SUPERUSER",
        )

        db.session.add(user)

        with pytest.raises(IntegrityError):
            db.session.commit()

        db.session.rollback()


def test_negative_failed_login_count_is_rejected(app):
    with app.app_context():
        user = User(
            full_name="Invalid Counter",
            email="invalid-counter@test.local",
            password_hash="test_hash",
            failed_login_count=-1,
        )

        db.session.add(user)

        with pytest.raises(IntegrityError):
            db.session.commit()

        db.session.rollback()


def test_duplicate_session_token_hash_is_rejected(app):
    with app.app_context():
        user = db.session.query(User).filter_by(
            email="admin@test.local"
        ).first()

        token_hash = "a" * 64
        expiry = datetime.now(timezone.utc)

        first_session = ServerSession(
            user_id=user.id,
            session_token_hash=token_hash,
            expires_at=expiry,
        )

        second_session = ServerSession(
            user_id=user.id,
            session_token_hash=token_hash,
            expires_at=expiry,
        )

        db.session.add(first_session)
        db.session.commit()

        db.session.add(second_session)

        with pytest.raises(IntegrityError):
            db.session.commit()

        db.session.rollback()


def test_session_foreign_key_rejects_nonexistent_user(app):
    with app.app_context():
        invalid_session = ServerSession(
            user_id=999999,
            session_token_hash="b" * 64,
            expires_at=datetime.now(timezone.utc),
        )

        db.session.add(invalid_session)

        with pytest.raises(IntegrityError):
            db.session.commit()

        db.session.rollback()
