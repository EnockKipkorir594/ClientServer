import re

from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.models import Comment, Ticket, TicketHistory, User, db
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER


def _create_user(app, email: str, role: str, full_name: str, is_active: bool = True) -> int:
    with app.app_context():
        user = User(
            full_name=full_name,
            email=email,
            password_hash=generate_password_hash("StrongPass123!"),
            role=role,
            is_active=is_active,
        )
        db.session.add(user)
        db.session.commit()
        return user.id


def _authed_client(app, user_id: int):
    client = app.test_client()
    with app.app_context():
        user = db.session.get(User, user_id)
        token = create_server_session(user)
    with client.session_transaction() as sess:
        sess["server_session_token"] = token
    return client


def _csrf_from_html(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, f"CSRF token not found in HTML: {html[:300]}"
    return match.group(1)


def _submit_form(client, page_url: str, post_url: str, data: dict):
    page = client.get(page_url)
    assert page.status_code == 200, f"GET {page_url} failed with {page.status_code}"
    token = _csrf_from_html(page.get_data(as_text=True))
    payload = dict(data)
    payload["csrf_token"] = token
    resp = client.post(post_url, data=payload, follow_redirects=True)
    assert resp.status_code == 200, (
        f"POST {post_url} returned {resp.status_code}: {resp.get_data(as_text=True)[:300]}"
    )
    return resp


def test_full_ticket_lifecycle_reject_reopen_confirm_and_closed_comment_block(app):
    req_id = _create_user(app, "req1@test.local", ROLE_USER, "Requester One")
    with app.app_context():
        tech1_id = User.query.filter_by(email="tech1@test.local").first().id

    requester_client = _authed_client(app, req_id)
    tech_client = _authed_client(app, tech1_id)

    _submit_form(
        requester_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "VPN tunnel drops every hour",
            "description": "Remote VPN disconnects after 60 minutes on work laptop.",
            "category": "Network and Connectivity",
            "priority": "HIGH",
        },
    )

    with app.app_context():
        ticket = Ticket.query.filter_by(title="VPN tunnel drops every hour").first()
        assert ticket is not None
        assert ticket.status == "OPEN"
        assert ticket.assigned_to is None
        ticket_id = ticket.id
        detail_url = f"/tickets/{ticket_id}"

    _submit_form(tech_client, detail_url, f"/tickets/{ticket_id}/claim", {})
    with app.app_context():
        assert db.session.get(Ticket, ticket_id).assigned_to == tech1_id

    _submit_form(
        tech_client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {"status": "IN_PROGRESS", "explanation": "Inspecting VPN gateway logs"},
    )
    with app.app_context():
        assert db.session.get(Ticket, ticket_id).status == "IN_PROGRESS"

    _submit_form(
        tech_client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {
            "status": "RESOLVED",
            "resolution": "Updated dead-peer detection timeout on VPN profile.",
        },
    )
    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "RESOLVED"
        assert ticket.resolved_at is not None

    _submit_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/resolution-decision",
        {
            "decision": "reject",
            "explanation": "Session still dropped after 60 minutes.",
        },
    )
    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "REOPENED"
        assert ticket.closed_at is None

    _submit_form(
        tech_client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {
            "status": "RESOLVED",
            "resolution": "Replaced corrupted local VPN adapter driver.",
        },
    )

    _submit_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/resolution-decision",
        {"decision": "confirm", "explanation": "Verified stable for 2 hours."},
    )

    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "CLOSED"
        assert ticket.closed_at is not None

        events = [
            h.event_type
            for h in TicketHistory.query.filter_by(ticket_id=ticket_id)
            .order_by(TicketHistory.id.asc())
            .all()
        ]
        assert events == [
            "CREATED",
            "CLAIMED",
            "STATUS_CHANGE",
            "STATUS_CHANGE",
            "RESOLUTION_REJECTED",
            "STATUS_CHANGE",
            "RESOLUTION_CONFIRMED",
        ]

    _submit_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/comments",
        {"comment": "Should not be saved on closed ticket"},
    )
    with app.app_context():
        assert Comment.query.filter_by(ticket_id=ticket_id).count() == 0


def test_admin_user_management_guards_and_updates(app):
    req2_id = _create_user(app, "req2@test.local", ROLE_USER, "Requester Two")
    with app.app_context():
        admin_id = User.query.filter_by(email="admin@test.local").first().id

    requester_client = _authed_client(app, req2_id)
    admin_client = _authed_client(app, admin_id)

    forbidden = requester_client.get("/admin/users", follow_redirects=True)
    assert forbidden.status_code == 200
    assert "Admin User &amp; System Overview" not in forbidden.get_data(as_text=True)

    admin_page = admin_client.get("/admin/users")
    assert admin_page.status_code == 200
    assert "req2@test.local" in admin_page.get_data(as_text=True)

    _submit_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{req2_id}/role",
        {"role": ROLE_TECHNICIAN},
    )
    with app.app_context():
        assert db.session.get(User, req2_id).role == ROLE_TECHNICIAN

    _submit_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{admin_id}/role",
        {"role": ROLE_USER},
    )
    with app.app_context():
        assert db.session.get(User, admin_id).role == ROLE_ADMIN

    _submit_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{req2_id}/status",
        {"is_active": "0"},
    )
    with app.app_context():
        assert db.session.get(User, req2_id).is_active is False
