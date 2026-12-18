import io
import pytest
from app.auth.services import create_server_session
from app.models import Comment, ServerSession, Ticket, TicketHistory, User, db
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN
from tests.conftest import post_form, register_user
from app.services import admin_service

def _assert_ok(resp, label: str):
    assert resp.status_code == 200, (
        f"{label} returned {resp.status_code}: {resp.get_data(as_text=True)[:400]}"
    )


def _login_client(app, email: str):
    client = app.test_client()
    with app.app_context():
        user = User.query.filter_by(email=email).first()
        assert user is not None, f"User {email} not found"
        token = create_server_session(user)
    with client.session_transaction() as sess:
        sess["server_session_token"] = token
    return client


def test_full_ticket_lifecycle_reject_reopen_confirm_and_closed_comment_block(app):
    reg_client = app.test_client()
    reg_resp = register_user(
        reg_client,
        "Requester One",
        "req1@test.local",
        "RequesterPass123!",
    )
    _assert_ok(reg_resp, "register requester")

    requester_client = _login_client(app, "req1@test.local")

    created = post_form(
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
    _assert_ok(created, "create ticket")

    with app.app_context():
        ticket = Ticket.query.filter_by(title="VPN tunnel drops every hour").first()
        assert ticket is not None
        assert ticket.status == "OPEN"
        assert ticket.assigned_to is None
        ticket_id = ticket.id
        tech1_id = User.query.filter_by(email="tech1@test.local").first().id

    detail_url = f"/tickets/{ticket_id}"
    tech_client = _login_client(app, "tech1@test.local")

    claimed = post_form(tech_client, detail_url, f"/tickets/{ticket_id}/claim", {})
    _assert_ok(claimed, "claim ticket")
    with app.app_context():
        claimed_ticket = db.session.get(Ticket, ticket_id)
        assert claimed_ticket.assigned_to == tech1_id
        assert claimed_ticket.status == "IN_PROGRESS"

    in_prog = post_form(
        tech_client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {"status": "IN_PROGRESS", "explanation": "Inspecting VPN gateway logs"},
    )
    _assert_ok(in_prog, "set IN_PROGRESS")
    with app.app_context():
        assert db.session.get(Ticket, ticket_id).status == "IN_PROGRESS"

    resolved = post_form(
        tech_client,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {
            "status": "RESOLVED",
            "resolution": "Updated dead-peer detection timeout on VPN profile.",
        },
    )
    _assert_ok(resolved, "set RESOLVED")
    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "RESOLVED"
        assert ticket.resolved_at is not None

    rejected = post_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/resolution-decision",
        {
            "action": "reject",
            "explanation": "Session still dropped after 60 minutes.",
        },
    )
    _assert_ok(rejected, "reject resolution")
    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)
        assert ticket.status == "OPEN"
        assert ticket.assigned_to is None
        assert ticket.closed_at is None

    tech_client_2 = _login_client(app, "tech1@test.local")

    re_claimed = post_form(tech_client_2, detail_url, f"/tickets/{ticket_id}/claim", {})
    _assert_ok(re_claimed, "re-claim ticket")

    re_resolved = post_form(
        tech_client_2,
        detail_url,
        f"/tickets/{ticket_id}/status",
        {
            "status": "RESOLVED",
            "resolution": "Replaced corrupted local VPN adapter driver.",
        },
    )
    _assert_ok(re_resolved, "re-resolve ticket")

    confirmed = post_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/resolution-decision",
        {"action": "confirm", "explanation": "Verified stable for 2 hours."},
    )
    _assert_ok(confirmed, "confirm resolution")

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
        assert events[0] == "CREATED"
        assert "CLAIMED" in events
        assert "STATUS_CHANGE" in events
        assert "RESOLUTION_REJECTED" in events
        assert "RESOLUTION_CONFIRMED" in events
        assert events[-1] == "RESOLUTION_CONFIRMED"

    blocked_comment = post_form(
        requester_client,
        detail_url,
        f"/tickets/{ticket_id}/comments",
        {"comment": "Should not be saved on closed ticket"},
    )
    _assert_ok(blocked_comment, "comment on closed ticket")
    with app.app_context():
        assert Comment.query.filter_by(ticket_id=ticket_id).count() == 0


def test_admin_user_management_guards_and_updates(app):
    reg_client = app.test_client()
    reg_resp = register_user(
        reg_client,
        "Requester Two",
        "req2@test.local",
        "RequesterPass123!",
    )
    _assert_ok(reg_resp, "register requester two")

    requester_client = _login_client(app, "req2@test.local")

    forbidden = requester_client.get("/admin/users", follow_redirects=True)
    _assert_ok(forbidden, "requester GET /admin/users")
    assert "Admin User &amp; System Overview" not in forbidden.get_data(as_text=True)

    admin_client = _login_client(app, "admin@test.local")

    with app.app_context():
        req2_id = User.query.filter_by(email="req2@test.local").first().id
        admin_id = User.query.filter_by(email="admin@test.local").first().id

    admin_page = admin_client.get("/admin/users")
    _assert_ok(admin_page, "admin GET /admin/users")
    assert "req2@test.local" in admin_page.get_data(as_text=True)

    role_resp = post_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{req2_id}/role",
        {"role": ROLE_TECHNICIAN},
    )
    _assert_ok(role_resp, "promote user to TECHNICIAN")
    with app.app_context():
        assert db.session.get(User, req2_id).role == ROLE_TECHNICIAN

    self_demote = post_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{admin_id}/role",
        {"role": "USER"},
    )
    _assert_ok(self_demote, "prevent admin self-demotion")
    with app.app_context():
        assert db.session.get(User, admin_id).role == ROLE_ADMIN

    deactivate = post_form(
        admin_client,
        "/admin/users",
        f"/admin/users/{req2_id}/status",
        {
        "is_active": "0",
        "reason": "Account deactivated for testing.",
        },
    )
    _assert_ok(deactivate, "deactivate user")
    with app.app_context():
        assert db.session.get(User, req2_id).is_active is False
        active_sessions = ServerSession.query.filter_by(user_id=req2_id, revoked_at=None).count()
        assert active_sessions == 0


def test_attachment_upload_download_and_legacy_service_guards(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "Requester Att", "att@test.local", "RequesterPass123!"),
        "register requester for attachment test",
    )
    req_client = _login_client(app, "att@test.local")

    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Attachment upload check",
            "description": "Need to attach diagnostic files to this ticket.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create ticket for attachment")

    with app.app_context():
        ticket = Ticket.query.filter_by(title="Attachment upload check").first()
        ticket_id = ticket.id
        admin = User.query.filter_by(email="admin@test.local").first()

        from app.services.ticket_service import update_ticket_status as legacy_update_status
        _, err, status_code = legacy_update_status(admin, ticket_id, "CLOSED", explanation="Override")
        assert status_code in (400, 403)
        assert err is not None

    bad_ext_resp = req_client.post(
        f"/tickets/{ticket_id}/attachments",
        data={"attachment": (io.BytesIO(b"sample log content"), "diag.log")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    _assert_ok(bad_ext_resp, "reject unsupported attachment format")
    assert "Unsupported file type" in bad_ext_resp.get_data(as_text=True)

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    upload_resp = req_client.post(
        f"/tickets/{ticket_id}/attachments",
        data={"attachment": (io.BytesIO(png_bytes), "diag.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    _assert_ok(upload_resp, "upload png attachment")
    assert "diag.png" in upload_resp.get_data(as_text=True)

    with app.app_context():
        from app.models.attachment import Attachment
        att = Attachment.query.filter_by(ticket_id=ticket_id, filename="diag.png").first()
        assert att is not None
        att_id = att.id

    dl_resp = req_client.get(f"/tickets/{ticket_id}/attachments/{att_id}/download")
    assert dl_resp.status_code == 200
    assert dl_resp.get_data() == png_bytes
