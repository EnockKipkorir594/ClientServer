from flask_wtf.csrf import generate_csrf
from pathlib import Path

import re
import subprocess
import sys

from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.extensions import db
from app.models import (
    AssignmentHistory,
    Comment,
    Notification,
    Resolution,
    ResolutionResponse,
    Ticket,
    TicketHistory,
    User,
)
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER
from app.services.status_workflows import (
    assign_ticket,
    claim_ticket,
    process_resolution_decision,
    update_ticket_status,
)
from app.tickets.services import (
    create_ticket_submission,
    get_ticket_by_reference,
    list_tickets_for_actor,
)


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
        assert ticket.priority == "MEDIUM"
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


def test_competing_claims_assignment_and_rejection_reopen_behavior(app):
    with app.app_context():
        requester = _make_user("req.wf@example.com", ROLE_USER, True, "Requester WF")
        tech1 = _make_user("tech1.wf@example.com", ROLE_TECHNICIAN, True, "Tech One")
        tech2 = _make_user("tech2.wf@example.com", ROLE_TECHNICIAN, True, "Tech Two")
        admin = _make_user("admin.wf@example.com", ROLE_ADMIN, True, "Admin WF")

        ticket, err = create_ticket_submission(
            requester=requester,
            title="Printer queue jammed on floor 2",
            description="Print jobs sit queued without printing on shared network printer.",
            category="Printers and Peripherals",
        )
        assert err is None

        ok_claim1, _ = claim_ticket(ticket, tech1)
        assert ok_claim1 is True
        assert ticket.assigned_to == tech1.id

        ok_claim2, _ = claim_ticket(ticket, tech2)
        assert ok_claim2 is False
        assert ticket.assigned_to == tech1.id

        ok_reassign_no_reason, _ = assign_ticket(ticket, admin, tech2.id, explanation="")
        assert ok_reassign_no_reason is False

        ok_reassign, _ = assign_ticket(
            ticket, admin, tech2.id, explanation="Escalating to second technician"
        )
        assert ok_reassign is True
        assert ticket.assigned_to == tech2.id
        assert ticket.status == "IN_PROGRESS"

        ok_res, _ = update_ticket_status(
            ticket,
            tech2,
            "RESOLVED",
            resolution="Cleared stuck spooler service and restarted print daemon.",
        )
        assert ok_res is True
        assert ticket.status == "RESOLVED"
        assert Resolution.query.filter_by(ticket_id=ticket.id).count() == 1

        ok_rej, _ = process_resolution_decision(
            ticket,
            requester,
            "reject",
            explanation="Printer jammed again on the next job.",
        )
        assert ok_rej is True
        assert ticket.status == "OPEN"
        assert ticket.assigned_to is None
        assert ResolutionResponse.query.filter_by(ticket_id=ticket.id).count() == 1

        ok_second_resp, _ = process_resolution_decision(
            ticket,
            requester,
            "confirm",
            explanation="Duplicate response should fail",
        )
        assert ok_second_resp is False
        assert AssignmentHistory.query.filter_by(ticket_id=ticket.id).count() >= 3


def test_internal_comment_privacy_and_notifications(app):
    with app.app_context():
        requester = _make_user("req.comm@example.com", ROLE_USER, True, "Requester Comm")
        tech = _make_user("tech.comm@example.com", ROLE_TECHNICIAN, True, "Tech Comm")
        req_id = requester.id
        tech_id = tech.id

        ticket, _ = create_ticket_submission(
            requester=requester,
            title="VPN gateway slow during peak hours",
            description="Throughput drops below 2 Mbps between 9am and 11am daily.",
            category="Network and Connectivity",
        )
        claim_ticket(ticket, tech)
        ticket_id = ticket.id

    tech_client = _login_client(app, tech_id)
    with app.app_context():
        db.session.add_all(
            [
                Comment(
                    ticket_id=ticket_id,
                    user_id=tech_id,
                    comment="Internal note: checking ISP peering saturation.",
                    visibility="INTERNAL",
                ),
                Comment(
                    ticket_id=ticket_id,
                    user_id=tech_id,
                    comment="Public update: investigating gateway load.",
                    visibility="PUBLIC",
                ),
            ]
        )
        db.session.commit()

    req_client = _login_client(app, req_id)
    detail_html = req_client.get(f"/tickets/{ticket_id}").get_data(as_text=True)
    assert "Public update: investigating gateway load." in detail_html
    assert "Internal note: checking ISP peering saturation." not in detail_html

    with app.app_context():
        notifs = Notification.query.filter_by(user_id=req_id, ticket_id=ticket_id).all()
        assert len(notifs) >= 1


def test_alembic_upgrade_head_on_fresh_sqlite(tmp_path):
    db_path = tmp_path / "migrated.db"
    script_path = tmp_path / "run_upgrade.py"
    script_path.write_text(
        "import os\n"
        "from app import create_app\n"
        "from app.config import Config\n"
        "from flask_migrate import upgrade\n\n"
        "class UpgradeConfig(Config):\n"
        "    SQLALCHEMY_DATABASE_URI = os.environ['TEST_DB_URI']\n"
        "    WTF_CSRF_ENABLED = False\n\n"
        "app = create_app(UpgradeConfig)\n"
        "with app.app_context():\n"
        "    upgrade()\n"
    )
    repo_root = str(Path(__file__).resolve().parents[1])
    env = dict(__import__("os").environ)
    env["SECRET_KEY"] = "test-secret-key"
    env["PYTHONPATH"] = repo_root
    env["TEST_DB_URI"] = f"sqlite:///{db_path}"
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"alembic upgrade failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"


def test_claim_sets_in_progress_and_unassigned_tech_cannot_comment(app):
    with app.app_context():
        requester = _make_user("req.claim@example.com", ROLE_USER, True, "Req Claim")
        tech1 = _make_user("tech1.claim@example.com", ROLE_TECHNICIAN, True, "Tech One")
        tech2 = _make_user("tech2.claim@example.com", ROLE_TECHNICIAN, True, "Tech Two")
        req_id = requester.id
        tech2_id = tech2.id

        ticket, _ = create_ticket_submission(
            requester=requester,
            title="Wi-Fi captive portal timeout",
            description="Guest and corporate SSIDs time out during certificate validation.",
            category="Network and Connectivity",
        )
        ok_claim, _ = claim_ticket(ticket, tech1)
        assert ok_claim is True
        assert ticket.status == "IN_PROGRESS"
        assert ticket.assigned_to == tech1.id
        ticket_id = ticket.id

    tech2_client = _login_client(app, tech2_id)
    csrf_val = ""
    for path in (f"/tickets/{ticket_id}", "/tickets/new", "/tickets"):
        page = tech2_client.get(path, follow_redirects=True).get_data(as_text=True)
        m = re.search(r'name=["\']?csrf_token["\']?[^>]*value=["\']([^"\']+)["\']', page)
        if not m:
            m = re.search(r'value=["\']([^"\']+)["\'][^>]*name=["\']?csrf_token["\']?', page)
        if m:
            csrf_val = m.group(1)
            break
        if csrf_val:
            break
    resp = tech2_client.post(
        f"/tickets/{ticket_id}/comments",
        data={"comment": "Unassigned tech comment should fail", "csrf_token": csrf_val},
        follow_redirects=True,
    )
    body_text = resp.get_data(as_text=True)
    assert "You are not authorized to comment on this ticket." in body_text, f"status={resp.status_code}, body={body_text[:1000]}"

    with app.app_context():
        assert Comment.query.filter_by(ticket_id=ticket_id).count() == 0
        assert req_id is not None


def test_admin_reopen_archive_and_restore_workflow(app):
    with app.app_context():
        requester = _make_user("req.arch@example.com", ROLE_USER, True, "Req Arch")
        tech = _make_user("tech.arch@example.com", ROLE_TECHNICIAN, True, "Tech Arch")
        admin = _make_user("admin.arch@example.com", ROLE_ADMIN, True, "Admin Arch")

        ticket, _ = create_ticket_submission(
            requester=requester,
            title="Laptop dock firmware issue",
            description="External monitors disconnect after waking laptop from sleep.",
            category="Hardware",
        )
        claim_ticket(ticket, tech)
        update_ticket_status(ticket, tech, "RESOLVED", resolution="Updated dock firmware.")
        process_resolution_decision(ticket, requester, "confirm", explanation="Fixed.")
        assert ticket.status == "CLOSED"

        from app.services.status_workflows import archive_ticket, reopen_closed_ticket, restore_ticket

        ok_reopen_no_reason, _ = reopen_closed_ticket(ticket, admin, reason="")
        assert ok_reopen_no_reason is False

        ok_reopen, _ = reopen_closed_ticket(ticket, admin, reason="Issue recurred after sleep")
        assert ok_reopen is True
        assert ticket.status == "OPEN"
        assert ticket.assigned_to is None
        assert ticket.closed_at is None

        claim_ticket(ticket, tech)
        update_ticket_status(ticket, tech, "RESOLVED", resolution="Re-resolved dock firmware.")
        process_resolution_decision(ticket, requester, "confirm", explanation="Confirmed fixed.")
        ok_arch, _ = archive_ticket(ticket, admin, reason="Completed and archived")
        assert ok_arch is True
        assert ticket.is_archived is True

        active_tickets = list_tickets_for_actor(admin, include_archived=False)
        assert all(t.id != ticket.id for t in active_tickets)

        archived_tickets = list_tickets_for_actor(admin, include_archived=True)
        assert any(t.id == ticket.id for t in archived_tickets)

        ok_rest, _ = restore_ticket(ticket, admin, reason="Restored for audit")
        assert ok_rest is True
        assert ticket.is_archived is False
