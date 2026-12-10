from app.models import Ticket, User, db
from app.services.ticket_service import claim_ticket
from tests.conftest import login_as, post_form, register_user


def create_ticket_via_form(client, title, description, category="Software", priority="HIGH"):
    return post_form(
        client,
        "/tickets/new",
        "/tickets",
        {
            "title": title,
            "description": description,
            "category": category,
            "priority": priority,
        },
    )


def test_ticket_creation_ownership_and_access_control(app, client):
    register_user(client, "Owner One", "owner1@test.local", "OwnerPass123!")
    register_user(client, "Other User", "other@test.local", "OtherPass123!")

    login_as(client, "owner1@test.local", "OwnerPass123!")
    resp = create_ticket_via_form(
        client,
        "VPN client keeps disconnecting",
        "Work VPN drops every 15 minutes when switching networks.",
        category="Network and Connectivity",
        priority="HIGH",
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "TKT-" in body
    assert "OPEN" in body

    with app.app_context():
        ticket = Ticket.query.first()
        owner1 = User.query.filter_by(email="owner1@test.local").first()
        assert ticket is not None
        assert ticket.created_by == owner1.id
        ticket_id = ticket.id

    post_form(client, "/dashboard", "/auth/logout", {})
    login_as(client, "other@test.local", "OtherPass123!")
    denied = client.get(f"/tickets/{ticket_id}", follow_redirects=True)
    assert "not authorized" in denied.get_data(as_text=True).lower()


def test_atomic_claim_prevents_double_assignment(app):
    with app.app_context():
        requester = User(
            full_name="Req User",
            email="req@test.local",
            password_hash="hashed",
            role="USER",
            is_active=True,
        )
        db.session.add(requester)
        db.session.flush()

        ticket = Ticket(
            ticket_reference="TKT-20261210-ABC123",
            title="Printer offline",
            description="Office laser printer is not responding over LAN.",
            category="Printers and Peripherals",
            priority="MEDIUM",
            status="OPEN",
            created_by=requester.id,
        )
        db.session.add(ticket)
        db.session.commit()
        ticket_id = ticket.id

        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        claimed, err1, code1 = claim_ticket(tech1, ticket_id)
        assert err1 is None and code1 == 200
        assert claimed.assigned_to == tech1.id

        conflict_ticket, err2, code2 = claim_ticket(tech2, ticket_id)
        assert conflict_ticket is None
        assert code2 == 409
        assert "already been claimed" in err2.lower()


def test_resolve_requires_explanation_and_requester_confirms_or_reopens(app, client):
    register_user(client, "Requester Workflow", "wf@test.local", "WfPass123!")
    login_as(client, "wf@test.local", "WfPass123!")
    created = create_ticket_via_form(
        client,
        "Email client not syncing",
        "Mail app fails to fetch new messages since morning.",
        category="Email and Collaboration",
        priority="MEDIUM",
    )
    assert created.status_code == 200

    with app.app_context():
        ticket = Ticket.query.first()
        assert ticket is not None
        ticket_id = ticket.id

    post_form(client, "/dashboard", "/auth/logout", {})
    login_as(client, "tech1@test.local", "TechPass123!")
    detail_url = f"/tickets/{ticket_id}"
    post_form(client, detail_url, f"/tickets/{ticket_id}/claim", {})

    bad_resolve = post_form(
        client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {"status": "RESOLVED", "resolution": ""},
    )
    assert "required" in bad_resolve.get_data(as_text=True).lower()

    good_resolve = post_form(
        client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {
            "status": "RESOLVED",
            "resolution": "Reconfigured IMAP sync settings and cleared cache.",
        },
    )
    assert "RESOLVED" in good_resolve.get_data(as_text=True)

    post_form(client, "/dashboard", "/auth/logout", {})
    login_as(client, "wf@test.local", "WfPass123!")
    reopened = post_form(
        client,
        detail_url,
        f"/tickets/{ticket_id}/resolve-decision",
        {"action": "reject", "explanation": "Issue returned after 10 minutes."},
    )
    assert "REOPENED" in reopened.get_data(as_text=True)
