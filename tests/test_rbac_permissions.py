from types import SimpleNamespace

from flask import jsonify

from app.auth.services import register_requester
from app.services.permissions import (
    ROLE_ADMIN,
    ROLE_TECHNICIAN,
    ROLE_USER,
    can_view_ticket,
    has_role,
    is_admin,
    is_requester,
    is_technician,
    roles_required,
)


def test_public_registration_always_creates_requester_role(app):
    with app.app_context():
        user, error = register_requester(
            full_name="Requester One",
            email="requester.one@example.com",
            password="StrongPassword123!",
            confirm_password="StrongPassword123!",
        )
        assert error is None
        assert user is not None
        assert user.role == ROLE_USER
        assert user.is_active is True


def test_role_and_active_status_checks():
    active_admin = SimpleNamespace(id=1, role=ROLE_ADMIN, is_active=True)
    active_tech = SimpleNamespace(id=2, role=ROLE_TECHNICIAN, is_active=True)
    active_user = SimpleNamespace(id=3, role=ROLE_USER, is_active=True)
    inactive_admin = SimpleNamespace(id=4, role=ROLE_ADMIN, is_active=False)

    assert is_admin(active_admin) is True
    assert is_technician(active_tech) is True
    assert is_requester(active_user) is True

    assert is_admin(inactive_admin) is False
    assert has_role(inactive_admin, ROLE_ADMIN) is False
    assert has_role(active_user, ROLE_ADMIN, ROLE_TECHNICIAN) is False
    assert has_role(None, ROLE_USER) is False


def test_ticket_visibility_rules_by_role_and_assignment():
    requester_a = SimpleNamespace(id=10, role=ROLE_USER, is_active=True)
    requester_b = SimpleNamespace(id=11, role=ROLE_USER, is_active=True)
    tech_a = SimpleNamespace(id=20, role=ROLE_TECHNICIAN, is_active=True)
    tech_b = SimpleNamespace(id=21, role=ROLE_TECHNICIAN, is_active=True)
    former_tech = SimpleNamespace(id=22, role=ROLE_TECHNICIAN, is_active=True)
    admin = SimpleNamespace(id=30, role=ROLE_ADMIN, is_active=True)

    unassigned_ticket = SimpleNamespace(id=1, requester_id=10, assigned_to_id=None)
    assigned_ticket = SimpleNamespace(id=2, requester_id=10, assigned_to_id=20)

    assert can_view_ticket(requester_a, assigned_ticket) is True
    assert can_view_ticket(requester_b, assigned_ticket) is False

    assert can_view_ticket(tech_a, unassigned_ticket) is True
    assert can_view_ticket(tech_a, assigned_ticket) is True
    assert can_view_ticket(tech_b, assigned_ticket) is False
    assert can_view_ticket(former_tech, assigned_ticket) is False
    assert (
        can_view_ticket(
            former_tech, assigned_ticket, retained_technician_ids={22}
        )
        is True
    )

    assert can_view_ticket(admin, assigned_ticket) is True


def test_roles_required_decorator_enforces_authentication_and_roles(app):
    @app.get("/api/admin-only")
    @roles_required(ROLE_ADMIN)
    def admin_only_endpoint():
        return jsonify({"ok": True}), 200

    client = app.test_client()

    unauth_resp = client.get(
        "/api/admin-only", headers={"Accept": "application/json"}
    )
    assert unauth_resp.status_code == 401

    with app.app_context():
        requester, error = register_requester(
            full_name="Normal Requester",
            email="normal.requester@example.com",
            password="StrongPassword123!",
            confirm_password="StrongPassword123!",
        )
        assert error is None
        requester_id = requester.id

    with client.session_transaction() as sess:
        sess["server_session_token"] = "non-existent-session-token"

    invalid_token_resp = client.get(
        "/api/admin-only", headers={"Accept": "application/json"}
    )
    assert invalid_token_resp.status_code == 401

    from app.auth.services import create_server_session
    from app.extensions import db
    from app.models import User

    with app.app_context():
        user = db.session.get(User, requester_id)
        token = create_server_session(user)

    with client.session_transaction() as sess:
        sess["server_session_token"] = token

    forbidden_resp = client.get(
        "/api/admin-only", headers={"Accept": "application/json"}
    )
    assert forbidden_resp.status_code == 403

    with app.app_context():
        admin_user = db.session.get(User, requester_id)
        admin_user.role = ROLE_ADMIN
        db.session.commit()

    allowed_resp = client.get(
        "/api/admin-only", headers={"Accept": "application/json"}
    )
    assert allowed_resp.status_code == 200
    assert allowed_resp.get_json() == {"ok": True}
