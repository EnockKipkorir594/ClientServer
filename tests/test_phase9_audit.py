
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.models import AuditLog, ServerSession, User, db
from app.services.audit_service import (
    list_audit_events,
    record_audit_event,
)
from app.services import admin_service
import pytest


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


def test_record_audit_event_identifies_user_and_system_actors(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        user_event = record_audit_event(
            action="TEST_USER_EVENT",
            actor=admin,
            target_type="User",
            target_id=admin.id,
            new_values={"role": "ADMIN"},
        )

        system_event = record_audit_event(
            action="TEST_SYSTEM_EVENT",
            target_type="Ticket",
            target_id=10,
        )

        db.session.commit()

        saved_user_event = db.session.get(AuditLog, user_event.id)
        saved_system_event = db.session.get(AuditLog, system_event.id)

        assert saved_user_event.actor_type == "USER"
        assert saved_user_event.actor_id == admin.id

        assert saved_system_event.actor_type == "SYSTEM"
        assert saved_system_event.actor_id is None


def test_audit_event_uses_callers_transaction(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        event = record_audit_event(
            action="ROLLBACK_TEST",
            actor=admin,
            target_type="User",
            target_id=admin.id,
        )

        db.session.flush()
        event_id = event.id

        assert db.session.get(AuditLog, event_id) is not None

        db.session.rollback()

        assert db.session.get(AuditLog, event_id) is None


def test_audit_viewer_is_accessible_to_admin_only(app):
    admin_client = _login_client(app, "admin@test.local")
    technician_client = _login_client(app, "tech1@test.local")

    admin_response = admin_client.get("/admin/audit")
    technician_response = technician_client.get("/admin/audit")

    assert admin_response.status_code == 200
    assert b"Audit Logs" in admin_response.data
    assert technician_response.status_code in (302, 403)

    with app.app_context():
        _create_user("requester@test.local")

    requester_client = _login_client(app, "requester@test.local")
    requester_response = requester_client.get("/admin/audit")

    assert requester_response.status_code in (302, 403)


def test_audit_viewer_applies_combined_filters(app):
    admin_client = _login_client(app, "admin@test.local")

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        record_audit_event(
            action="FILTER_MATCH",
            target_type="Ticket",
            target_id=42,
            reason="Matching system event",
        )

        record_audit_event(
            action="FILTER_OTHER",
            actor=admin,
            target_type="Ticket",
            target_id=42,
            reason="Different action and actor",
        )

        db.session.commit()

    today = datetime.now(timezone.utc).date().isoformat()

    response = admin_client.get(
        "/admin/audit",
        query_string={
            "action": "FILTER_MATCH",
            "actor": "SYSTEM",
            "target_type": "Ticket",
            "target_id": "42",
            "date_from": today,
            "date_to": today,
        },
    )

    assert response.status_code == 200

    html = response.get_data(as_text=True)
    table_body = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]

    assert "FILTER_MATCH" in table_body
    assert "Matching system event" in table_body
    assert "FILTER_OTHER" not in table_body


def test_audit_viewer_handles_pagination_and_invalid_page(app):
    admin_client = _login_client(app, "admin@test.local")

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        for number in range(26):
            record_audit_event(
                action="PAGINATION_TEST",
                actor=admin,
                target_type="Test",
                target_id=number + 1,
            )

        db.session.commit()

    second_page = admin_client.get(
        "/admin/audit",
        query_string={"page": "2"},
    )

    invalid_page = admin_client.get(
        "/admin/audit",
        query_string={"page": "not-a-number"},
    )

    assert second_page.status_code == 200
    assert b"Page 2 of 2" in second_page.data

    assert invalid_page.status_code == 200
    assert b"Page 1 of 2" in invalid_page.data


def test_inactive_admin_cannot_list_audit_events(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        admin.is_active = False
        db.session.commit()

        pagination, error = list_audit_events(admin=admin)

        assert pagination is None
        assert error == "Only active administrators can view audit logs."


def test_audit_viewer_has_no_mutation_routes(app):
    admin_client = _login_client(app, "admin@test.local")

    post_response = admin_client.post("/admin/audit")
    edit_response = admin_client.get("/admin/audit/1/edit")
    delete_response = admin_client.post("/admin/audit/1/delete")

    assert post_response.status_code == 405
    assert edit_response.status_code == 404
    assert delete_response.status_code == 404



def test_role_change_rolls_back_if_audit_recording_fails(app, monkeypatch):
    original_record = admin_service.record_audit_event

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        target = User.query.filter_by(email="tech1@test.local").first()

        assert admin is not None
        assert target is not None

        target_id = target.id
        create_server_session(target)

        def fail_after_recording(*args, **kwargs):
            original_record(*args, **kwargs)
            raise RuntimeError("simulated audit failure")

        monkeypatch.setattr(
            admin_service,
            "record_audit_event",
            fail_after_recording,
        )

        with pytest.raises(RuntimeError, match="simulated audit failure"):
            admin_service.update_user_role(admin, target_id, "ADMIN")

        db.session.expire_all()

        persisted_user = db.session.get(User, target_id)
        persisted_session = ServerSession.query.filter_by(
            user_id=target_id
        ).one()

        assert persisted_user.role == "TECHNICIAN"
        assert persisted_session.revoked_at is None

        assert AuditLog.query.filter_by(
            action="USER_ROLE_CHANGED",
            target_id=target_id,
        ).count() == 0


def test_session_revocations_are_recorded_in_account_audit_events(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        technician = User.query.filter_by(email="tech1@test.local").first()
        requester = User.query.filter_by(email="tech2@test.local").first()

        assert admin is not None
        assert technician is not None
        assert requester is not None

        technician_id = technician.id
        requester_id = requester.id

        create_server_session(technician)
        create_server_session(requester)

        result, error, status = admin_service.update_user_role(
            admin, technician_id, "ADMIN"
        )

        assert error is None
        assert status == 200

        role_event = AuditLog.query.filter_by(
            action="USER_ROLE_CHANGED",
            target_id=technician_id,
        ).one()

        assert role_event.old_values["role"] == "TECHNICIAN"
        assert role_event.new_values["role"] == "ADMIN"
        assert role_event.new_values["sessions_revoked"] == 1

        result, error, status = admin_service.update_user_status(
            admin,
            requester_id,
            False,
            reason="Account deactivated for audit verification.",
        )

        assert error is None
        assert status == 200

        status_event = AuditLog.query.filter_by(
            action="USER_ACCOUNT_STATUS_CHANGED",
            target_id=requester_id,
        ).one()

        assert status_event.old_values["is_active"] is True
        assert status_event.new_values["is_active"] is False
        assert status_event.new_values["sessions_revoked"] == 1
        assert status_event.reason == (
            "Account deactivated for audit verification."
        )
