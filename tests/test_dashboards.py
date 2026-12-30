from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models import Ticket, User
from unittest.mock import patch

def _create_requester(email, name):
    requester = User(
        full_name=name,
        email=email,
        password_hash=generate_password_hash("RequesterPass123!"),
        role="USER",
        is_active=True,
    )
    db.session.add(requester)
    db.session.commit()
    return requester


def _create_ticket(requester, reference, title):
    ticket = Ticket(
        ticket_reference=reference,
        title=title,
        description=f"Description for {title}",
        category="Hardware",
        priority="MEDIUM",
        status="OPEN",
        created_by=requester.id,
        assigned_to=None,
        is_archived=False,
    )
    db.session.add(ticket)
    db.session.commit()
    return ticket


def _login(client, email, password):
    return client.post(
        "/auth/login",
        data={
            "email": email,
            "password": password,
        },
        follow_redirects=True,
    )


def test_successful_login_redirects_each_role_to_correct_dashboard(app):
    with app.app_context():
        requester = _create_requester(
            "dashboard.requester@test.local",
            "Dashboard Requester",
        )


    role_credentials = [
        (
            "dashboard.requester@test.local",
            "RequesterPass123!",
            "/dashboard/requester",
        ),
        (
            "tech1@test.local",
            "TechPass123!",
            "/dashboard/technician",
        ),
        (
            "admin@test.local",
            "AdminPass123!",
            "/dashboard/admin",
        ),
    ]

    for email, password, expected_path in role_credentials:
        client = app.test_client()

        response = _login(client, email, password)

        assert response.status_code == 200
        assert response.request.path == expected_path


def test_requester_dashboard_only_displays_own_tickets(app):
    with app.app_context():
        requester_a = _create_requester(
            "requester.a@test.local",
            "Requester A",
        )
        requester_b = _create_requester(
            "requester.b@test.local",
            "Requester B",
        )

        _create_ticket(
            requester_a,
            "TKT-20261230-AAAAAA",
            "Requester A Private Ticket",
        )
        _create_ticket(
            requester_b,
            "TKT-20261230-BBBBBB",
            "Requester B Private Ticket",
        )

    client = app.test_client()

    response = _login(
        client,
        "requester.a@test.local",
        "RequesterPass123!",
    )

    assert response.status_code == 200
    assert b"Requester A Private Ticket" in response.data
    assert b"Requester B Private Ticket" not in response.data


def test_requester_cannot_access_technician_or_admin_dashboard(app):
    with app.app_context():
        _create_requester(
            "dashboard.access@test.local",
            "Dashboard Access Requester",
        )

    client = app.test_client()

    _login(
        client,
        "dashboard.access@test.local",
        "RequesterPass123!",
    )

    technician_response = client.get(
        "/dashboard/technician",
        follow_redirects=False,
    )
    admin_response = client.get(
        "/dashboard/admin",
        follow_redirects=False,
    )

    assert technician_response.status_code == 302
    assert admin_response.status_code == 302
    assert technician_response.location.endswith("/dashboard")
    assert admin_response.location.endswith("/dashboard")


def test_technician_cannot_access_requester_or_admin_dashboard(client):
    _login(
        client,
        "tech1@test.local",
        "TechPass123!",
    )

    requester_response = client.get(
        "/dashboard/requester",
        follow_redirects=False,
    )
    admin_response = client.get(
        "/dashboard/admin",
        follow_redirects=False,
    )

    assert requester_response.status_code == 302
    assert admin_response.status_code == 302


def test_admin_cannot_access_requester_or_technician_dashboard(client):
    _login(
        client,
        "admin@test.local",
        "AdminPass123!",
    )

    requester_response = client.get(
        "/dashboard/requester",
        follow_redirects=False,
    )
    technician_response = client.get(
        "/dashboard/technician",
        follow_redirects=False,
    )

    assert requester_response.status_code == 302
    assert technician_response.status_code == 302


def test_dashboard_requires_authentication(client):
    response = client.get(
        "/dashboard",
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert "/auth/login" in response.location


def test_invalid_role_dashboard_revokes_session_and_redirects_to_login(app):
    from flask import session
    from app.routes.main import dashboard

    with app.test_request_context("/dashboard"):
        session["server_session_token"] = "test-session-token"

        with patch("app.routes.main.g") as mocked_g:
            mocked_g.current_user = User(
                full_name="Invalid Role User",
                email="invalid.role@test.local",
                password_hash="unused",
                role="UNKNOWN",
                is_active=True,
            )

            with patch(
                "app.routes.main.revoke_server_session"
            ) as revoke_session:
                response = dashboard.__wrapped__()

        assert "server_session_token" not in session

    assert response.status_code == 302
    assert response.location.endswith("/auth/login")

    revoke_session.assert_called_once_with(
        "test-session-token",
        reason="INVALID_ROLE",
    )
