import re

from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.extensions import db
from app.models import User
from app.models.ticket_history import TicketHistory
from app.models.ticket import Ticket
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER
from app.tickets.services import create_ticket_submission, get_ticket_by_reference, list_tickets_for_actor


def _make_user(email: str, role: str = ROLE_USER, is_active: bool = True, name: str = "User"):
    user = User(
        full_name=name,
        email=email,
        password_hash=generate_password_hash("StrongPassword123!"),
        role=role,
        is_active=is_active,
    )
    db.session.add(user)
    db.session.commit()
    return user


def _login_client(app, user_id: int):
    client = app.test_client()
    with app.app_context():
        user = db.session.get(User, user_id)
        token = create_server_session(user)
    with client.session_transaction() as sess:
        sess["server_session_token"] = token
    return client


def test_create_ticket_submission_sets_open_status_reference_and_history(app):
    with app.app_context():
        requester = _make_user("req1@example.com", ROLE_USER, True, "Requester One")

        ticket, error = create_ticket_submission(
            requester=requester,
            title="Cannot connect to Wi-Fi",
            description="Laptop drops corporate Wi-Fi authentication every few minutes.",
            category="Network and Connectivity",
            priority="HIGH",
        )
        assert error is None
        assert ticket is not None
        assert ticket.id is not None
        assert ticket.status == "OPEN"
        assert ticket.created_by == requester.id
        assert ticket.assigned_to is None
        assert re.fullmatch(r"TKT-\d{8}-[0-9A-F]{6}", ticket.ticket_reference)

        fetched = get_ticket_by_reference(ticket.ticket_reference)
        assert fetched is not None
        assert fetched.id == ticket.id

        history = TicketHistory.query.filter_by(ticket_id=ticket.id).all()
        assert len(history) == 1
        assert history[0].event_type == "CREATED"
        assert history[0].new_value == "OPEN"
        assert history[0].changed_by == requester.id


def test_create_ticket_validation_rejects_invalid_inputs(app):
    with app.app_context():
        requester = _make_user("req2@example.com", ROLE_USER, True, "Requester Two")

        ticket, error = create_ticket_submission(
            requester=requester,
            title="Bad",
            description="Too short",
            category="Invalid Category",
            priority="URGENT",
        )
        assert ticket is None
        assert error is not None
        assert Ticket.query.count() == 0


def test_ticket_routes_enforce_role_and_ownership_visibility(app):
    with app.app_context():
        req_a = _make_user("owner.a@example.com", ROLE_USER, True, "Owner A")
        req_b = _make_user("owner.b@example.com", ROLE_USER, True, "Owner B")
        tech = _make_user("tech.one@example.com", ROLE_TECHNICIAN, True, "Tech One")
        admin = _make_user("admin.one@example.com", ROLE_ADMIN, True, "Admin One")

        req_a_id = req_a.id
        req_b_id = req_b.id
        tech_id = tech.id
        admin_id = admin.id

        ticket_a, err_a = create_ticket_submission(
            requester=req_a,
            title="Email client stuck syncing",
            description="Outlook hangs on startup after password rotation.",
            category="Email and Collaboration",
            priority="MEDIUM",
        )
        assert err_a is None
        ticket_a_id = ticket_a.id

    tech_client = _login_client(app, tech_id)
    new_form_resp = tech_client.get("/tickets/new")
    assert new_form_resp.status_code == 302

    req_a_client = _login_client(app, req_a_id)
    detail_own = req_a_client.get(f"/tickets/{ticket_a_id}")
    assert detail_own.status_code == 200

    req_b_client = _login_client(app, req_b_id)
    detail_other = req_b_client.get(f"/tickets/{ticket_a_id}")
    assert detail_other.status_code == 302

    admin_client = _login_client(app, admin_id)
    detail_admin = admin_client.get(f"/tickets/{ticket_a_id}")
    assert detail_admin.status_code == 200

    with app.app_context():
        req_a_user = db.session.get(User, req_a_id)
        visible_for_a = list_tickets_for_actor(req_a_user)
        assert [t.id for t in visible_for_a] == [ticket_a_id]
