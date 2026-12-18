
from datetime import datetime, timedelta, timezone

import pytest
from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.models import AuditLog, ServerSession, User, db
from app.services import admin_session_service


def _login_client(app, email):
    client = app.test_client()

    with app.app_context():
        user = User.query.filter_by(email=email).first()
        assert user is not None
        token = create_server_session(user)

    with client.session_transaction() as session:
        session["server_session_token"] = token

    return client


def _create_user(email, role="USER", is_active=True):
    user = User(
        full_name=email.split("@")[0],
        email=email,
        password_hash=generate_password_hash("TestPass123!"),
        role=role,
        is_active=is_active,
    )
    db.session.add(user)
    db.session.commit()
    return user


def test_admin_can_list_another_users_active_sessions(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        create_server_session(target)

        sessions, error, status = (
            admin_session_service.list_user_active_sessions(
                admin, target.id
            )
        )

        assert error is None
        assert status == 200
        assert len(sessions) == 1
        assert sessions[0].user_id == target.id


def test_admin_cannot_list_own_sessions(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        sessions, error, status = (
            admin_session_service.list_user_active_sessions(
                admin, admin.id
            )
        )

        assert sessions is None
        assert status == 400
        assert "another user's sessions" in error


def test_non_admin_cannot_manage_sessions(app):
    with app.app_context():
        technician = User.query.filter_by(email="tech1@test.local").first()
        target = User.query.filter_by(email="tech2@test.local").first()

        sessions, error, status = (
            admin_session_service.list_user_active_sessions(
                technician, target.id
            )
        )

        assert sessions is None
        assert status == 403

        session_record, error, status = (
            admin_session_service.revoke_user_session(
                technician,
                target.id,
                1,
                "Testing authorization",
            )
        )

        assert session_record is None
        assert status == 403


def test_admin_sessions_page_is_admin_only(app):
    admin_client = _login_client(app, "admin@test.local")
    technician_client = _login_client(app, "tech1@test.local")

    with app.app_context():
        target = User.query.filter_by(email="tech2@test.local").first()
        target_id = target.id
        create_server_session(target)

    admin_response = admin_client.get(
        f"/admin/users/{target_id}/sessions"
    )

    technician_response = technician_client.get(
        f"/admin/users/{target_id}/sessions"
    )

    assert admin_response.status_code == 200
    assert b"User Sessions" in admin_response.data
    assert b"Revoke Session" in admin_response.data

    assert technician_response.status_code in (302, 403)


def test_admin_revokes_only_selected_session_and_records_audit(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        create_server_session(target)
        create_server_session(target)

        sessions = ServerSession.query.filter_by(
            user_id=target.id
        ).order_by(ServerSession.id.asc()).all()

        selected_id = sessions[0].id
        other_id = sessions[1].id
        target_id = target.id
        admin_id = admin.id

        revoked, error, status = (
            admin_session_service.revoke_user_session(
                admin,
                target_id,
                selected_id,
                "Administrator security review",
            )
        )

        assert error is None
        assert status == 200
        assert revoked.id == selected_id

        db.session.expire_all()

        selected = db.session.get(ServerSession, selected_id)
        other = db.session.get(ServerSession, other_id)

        assert selected is not None
        assert selected.revoked_at is not None
        assert selected.revoke_reason == "ADMIN_REVOKED"

        assert other is not None
        assert other.revoked_at is None

        event = AuditLog.query.filter_by(
            action="ADMIN_SESSION_REVOKED",
            target_id=selected_id,
        ).one()

        assert event.actor_id == admin_id
        assert event.actor_type == "USER"
        assert event.target_type == "ServerSession"
        assert event.reason == "Administrator security review"
        assert event.new_values["user_id"] == target_id
        assert event.new_values["revoke_reason"] == "ADMIN_REVOKED"


def test_admin_cannot_revoke_another_users_session(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        first_user = User.query.filter_by(email="tech1@test.local").first()
        second_user = User.query.filter_by(email="tech2@test.local").first()

        create_server_session(first_user)

        session_record = ServerSession.query.filter_by(
            user_id=first_user.id
        ).one()

        result, error, status = (
            admin_session_service.revoke_user_session(
                admin,
                second_user.id,
                session_record.id,
                "Ownership test",
            )
        )

        assert result is None
        assert status == 404

        db.session.refresh(session_record)
        assert session_record.revoked_at is None


def test_session_revocation_requires_valid_reason(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        create_server_session(target)

        session_record = ServerSession.query.filter_by(
            user_id=target.id
        ).one()

        for reason in ("", "   ", "x" * 501):
            result, error, status = (
                admin_session_service.revoke_user_session(
                    admin,
                    target.id,
                    session_record.id,
                    reason,
                )
            )

            assert result is None
            assert status == 400

        db.session.refresh(session_record)
        assert session_record.revoked_at is None


def test_already_revoked_or_expired_sessions_cannot_be_revoked(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        create_server_session(target)
        create_server_session(target)

        sessions = ServerSession.query.filter_by(
            user_id=target.id
        ).order_by(ServerSession.id.asc()).all()

        revoked_session = sessions[0]
        expired_session = sessions[1]

        revoked_session.revoked_at = datetime.now(timezone.utc)
        revoked_session.revoke_reason = "LOGOUT"

        expired_session.expires_at = (
            datetime.now(timezone.utc) - timedelta(minutes=5)
        )

        db.session.commit()

        for session_record in (revoked_session, expired_session):
            result, error, status = (
                admin_session_service.revoke_user_session(
                    admin,
                    target.id,
                    session_record.id,
                    "Validation test",
                )
            )

            assert result is None
            assert status == 400

        assert AuditLog.query.filter_by(
            action="ADMIN_SESSION_REVOKED"
        ).count() == 0


def test_session_revocation_rolls_back_if_audit_recording_fails(
    app, monkeypatch
):
    original_record = admin_session_service.record_audit_event

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        create_server_session(target)

        session_record = ServerSession.query.filter_by(
            user_id=target.id
        ).one()

        session_id = session_record.id
        target_id = target.id

        def fail_after_recording(*args, **kwargs):
            original_record(*args, **kwargs)
            raise RuntimeError("simulated audit failure")

        monkeypatch.setattr(
            admin_session_service,
            "record_audit_event",
            fail_after_recording,
        )

        with pytest.raises(RuntimeError, match="simulated audit failure"):
            admin_session_service.revoke_user_session(
                admin,
                target_id,
                session_id,
                "Rollback test",
            )

        db.session.expire_all()

        persisted_session = db.session.get(ServerSession, session_id)

        assert persisted_session is not None
        assert persisted_session.revoked_at is None
        assert persisted_session.revoke_reason is None

        assert AuditLog.query.filter_by(
            action="ADMIN_SESSION_REVOKED",
            target_id=session_id,
        ).count() == 0


def test_admin_can_revoke_session_through_admin_route(app):
    admin_client = _login_client(app, "admin@test.local")

    with app.app_context():
        target = User.query.filter_by(email="tech1@test.local").first()
        create_server_session(target)

        session_record = ServerSession.query.filter_by(
            user_id=target.id
        ).first()

        target_id = target.id
        session_id = session_record.id

    response = admin_client.post(
        f"/admin/users/{target_id}/sessions/{session_id}/revoke",
        data={"reason": "Administrator security review"},
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith(
        f"/admin/users/{target_id}/sessions"
    )

    with app.app_context():
        revoked_session = db.session.get(ServerSession, session_id)

        assert revoked_session.revoked_at is not None
        assert revoked_session.revoke_reason == "ADMIN_REVOKED"

        audit_event = AuditLog.query.filter_by(
            action="ADMIN_SESSION_REVOKED",
            target_id=session_id,
        ).first()

        assert audit_event is not None
        assert audit_event.reason == "Administrator security review"


def test_admin_can_revoke_session_through_post_route(app):
    admin_client = _login_client(app, "admin@test.local")

    with app.app_context():
        target = User.query.filter_by(email="tech1@test.local").first()
        target_id = target.id

        create_server_session(target)

        session_record = ServerSession.query.filter_by(
            user_id=target_id
        ).first()
        session_id = session_record.id

    response = admin_client.post(
        f"/admin/users/{target_id}/sessions/{session_id}/revoke",
        data={"reason": "Administrative security review"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith(
        f"/admin/users/{target_id}/sessions"
    )

    with app.app_context():
        session_record = db.session.get(ServerSession, session_id)

        assert session_record.revoked_at is not None
        assert session_record.revoke_reason == "ADMIN_REVOKED"

        audit_event = AuditLog.query.filter_by(
            action="ADMIN_SESSION_REVOKED",
            target_id=session_id,
        ).first()

        assert audit_event is not None
        assert audit_event.reason == "Administrative security review"