import importlib.util
from pathlib import Path
from types import SimpleNamespace

from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session, register_requester
from app.extensions import db
from app.models import User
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


def _load_legacy_ticket_model():
    models_file = Path(__file__).resolve().parent.parent / "app" / "models.py"
    spec = importlib.util.spec_from_file_location("app_legacy_models", models_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Ticket


Ticket = _load_legacy_ticket_model()


def _create_user(email, role=ROLE_USER, is_active=True, full_name="Test User"):
    user = User(
        full_name=full_name,
        email=email,
        password_hash=generate_password_hash("StrongPassword123!"),
        role=role,
        is_active=is_active,
    )
    db.session.add(user)
    db.session.commit()
    return user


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


def test_ticket_visibility_with_real_ticket_model_instances(app):
    with app.app_context():
        requester_a = _create_user("req.a@example.com", ROLE_USER, True, "Req A")
        requester_b = _create_user("req.b@example.com", ROLE_USER, True, "Req B")
        tech_a = _create_user("tech.a@example.com", ROLE_TECHNICIAN, True, "Tech A")
        tech_b = _create_user("tech.b@example.com", ROLE_TECHNICIAN, True, "Tech B")
        former_tech = _create_user("tech.prev@example.com", ROLE_TECHNICIAN, True, "Prev Tech")
        admin = _create_user("admin.one@example.com", ROLE_ADMIN, True, "Admin One")

        unassigned_ticket = Ticket(
            ticket_reference="TKT-20261211-000001",
            title="VPN unreachable",
            description="Cannot connect to office VPN",
            category="Network and Connectivity",
            priority="MEDIUM",
            status="OPEN",
            created_by=requester_a.id,
            assigned_to=None,
        )
        assigned_ticket = Ticket(
            ticket_reference="TKT-20261211-000002",
            title="Laptop battery drain",
            description="Battery drops rapidly under load",
            category="Hardware",
            priority="HIGH",
            status="IN_PROGRESS",
            created_by=requester_a.id,
            assigned_to=tech_a.id,
        )
        db.session.add_all([unassigned_ticket, assigned_ticket])
        db.session.commit()

        assert can_view_ticket(requester_a, assigned_ticket) is True
        assert can_view_ticket(requester_b, assigned_ticket) is False

        assert can_view_ticket(tech_a, unassigned_ticket) is True
        assert can_view_ticket(tech_a, assigned_ticket) is True
        assert can_view_ticket(tech_b, assigned_ticket) is False
        assert can_view_ticket(former_tech, assigned_ticket) is False
        assert (
            can_view_ticket(
                former_tech,
                assigned_ticket,
                retained_technician_ids={former_tech.id},
            )
            is True
        )

        assert can_view_ticket(admin, assigned_ticket) is True


def test_roles_required_decorator_and_routes(app):
    @app.get("/api/admin-only")
    @roles_required(ROLE_ADMIN)
    def admin_only_endpoint():
        return {"ok": True}, 200

    client = app.test_client()

    unauth_resp = client.get(
        "/api/admin-only", headers={"Accept": "application/json"}
    )
    assert unauth_resp.status_code == 401

    with app.app_context():
        requester = _create_user("endpoint.user@example.com", ROLE_USER, True, "Endpoint User")
        requester_id = requester.id
        token = create_server_session(requester)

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
