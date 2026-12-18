import io
from werkzeug.security import generate_password_hash

from app.auth.services import create_server_session
from app.models import Attachment, Comment, Ticket, User, db
from app.models.assignment import AssignmentHistory
from app.models.access_revocation import TicketAccessRevocation
from app.models.audit_log import AuditLog
from app.services.permissions import can_view_ticket
from app.services.technician_service import (
    list_technician_workloads,
    list_retained_technicians_for_ticket,
    revoke_retained_technician_access,
)
from app.services.status_workflows import assign_ticket
from app.tickets.services import list_tickets_for_actor
from datetime import datetime, timezone

import pytest

from app.models.notification import Notification

def _create_ticket(requester, technician, reference, status, archived=False):
    ticket = Ticket(
        ticket_reference=reference,
        title=f"Test ticket {reference}",
        description="Workload test ticket",
        category="Hardware",
        created_by=requester.id,
        assigned_to=technician.id if technician else None,
        status=status,
        is_archived=archived,
    )
    db.session.add(ticket)
    return ticket


def _login_client(app, email):
    client = app.test_client()

    with app.app_context():
        user = User.query.filter_by(email=email).first()
        assert user is not None
        token = create_server_session(user)

    with client.session_transaction() as session:
        session["server_session_token"] = token

    return client


def test_workload_counts_only_active_and_awaiting_tickets(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        requester = admin
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        _create_ticket(requester, tech1, "WL-001", "IN_PROGRESS")
        _create_ticket(requester, tech1, "WL-002", "IN_PROGRESS")
        _create_ticket(requester, tech1, "WL-003", "RESOLVED")
        _create_ticket(requester, tech1, "WL-004", "CLOSED")

        _create_ticket(
            requester, tech1, "WL-005", "IN_PROGRESS", archived=True
        )
        _create_ticket(
            requester, tech1, "WL-006", "RESOLVED", archived=True
        )

        db.session.commit()

        workloads, error = list_technician_workloads(admin)

        assert error is None
        assert len(workloads) == 2

        by_id = {
            item["technician"].id: item
            for item in workloads
        }

        assert by_id[tech1.id]["active_workload"] == 2
        assert by_id[tech1.id]["awaiting_confirmation"] == 1
        assert by_id[tech1.id]["total_assigned"] == 3

        assert by_id[tech2.id]["active_workload"] == 0
        assert by_id[tech2.id]["awaiting_confirmation"] == 0
        assert by_id[tech2.id]["total_assigned"] == 0


def test_workload_excludes_inactive_technicians(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        inactive_tech = User(
            full_name="Inactive Technician",
            email="inactive-tech@test.local",
            password_hash=generate_password_hash("TestPass123!"),
            role="TECHNICIAN",
            is_active=False,
        )
        db.session.add(inactive_tech)
        db.session.commit()

        workloads, error = list_technician_workloads(admin)

        assert error is None

        technician_ids = {
            item["technician"].id
            for item in workloads
        }

        assert inactive_tech.id not in technician_ids


def test_only_active_admin_can_view_technician_workloads(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        technician = User.query.filter_by(email="tech1@test.local").first()

        workloads, error = list_technician_workloads(technician)

        assert workloads is None
        assert error is not None

        admin.is_active = False
        db.session.commit()

        workloads, error = list_technician_workloads(admin)

        assert workloads is None
        assert error is not None


def test_technician_workload_page_is_admin_only(app):
    admin_client = _login_client(app, "admin@test.local")
    technician_client = _login_client(app, "tech1@test.local")

    admin_response = admin_client.get("/admin/technicians")
    technician_response = technician_client.get("/admin/technicians")

    assert admin_response.status_code == 200
    assert b"Technician Workloads" in admin_response.data

    assert technician_response.status_code in (302, 403)


def _create_reassigned_ticket(admin, tech1, tech2, reference):
    """Create a ticket and reassign it from tech1 to tech2."""

    ticket = Ticket(
        ticket_reference=reference,
        title=f"Retained access test {reference}",
        description="Testing retained technician access.",
        category="Hardware",
        created_by=admin.id,
        assigned_to=tech1.id,
        status="IN_PROGRESS",
        is_archived=False,
    )

    db.session.add(ticket)
    db.session.commit()

    success, message = assign_ticket(
        ticket=ticket,
        admin=admin,
        technician_id=tech2.id,
        explanation="Reassigned for retained-access testing.",
    )

    assert success, message

    db.session.refresh(ticket)

    return ticket


def test_former_technician_retains_ticket_access_after_reassignment(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-001"
        )

        history = AssignmentHistory.query.filter_by(
            ticket_id=ticket.id,
            from_technician_id=tech1.id,
            to_technician_id=tech2.id,
        ).first()

        assert history is not None

        assert can_view_ticket(tech1, ticket) is True
        assert can_view_ticket(tech2, ticket) is True

        former_tech_tickets = list_tickets_for_actor(tech1)

        assert ticket in former_tech_tickets


def test_revocation_blocks_former_technician_access_and_is_audited(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-002"
        )

        revocation, error = revoke_retained_technician_access(
            admin=admin,
            ticket_id=ticket.id,
            technician_id=tech1.id,
            reason="Technician no longer requires ticket access.",
        )

        assert error is None
        assert revocation is not None
        assert revocation.user_id == tech1.id
        assert revocation.revoked_by == admin.id

        assert can_view_ticket(tech1, ticket) is False
        assert ticket not in list_tickets_for_actor(tech1)

        audit = AuditLog.query.filter_by(
            action="TECHNICIAN_ACCESS_REVOKED",
            target_type="Ticket",
            target_id=ticket.id,
        ).one()

        assert audit.actor_id == admin.id
        assert audit.reason == (
            "Technician no longer requires ticket access."
        )

        assert audit.old_values == {
            "technician_id": tech1.id,
            "retained_access": True,
        }

        assert audit.new_values == {
            "technician_id": tech1.id,
            "retained_access": False,
        }


def test_current_assignee_retains_access_despite_old_revocation(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-003"
        )

        db.session.add(
            TicketAccessRevocation(
                ticket_id=ticket.id,
                user_id=tech2.id,
                revoked_by=admin.id,
                reason="Historical revocation record.",
            )
        )
        db.session.commit()

        # Current assignment takes precedence over retained-access revocation.
        assert ticket.assigned_to == tech2.id
        assert can_view_ticket(tech2, ticket) is True
        assert ticket in list_tickets_for_actor(tech2)


def test_admin_can_list_retained_technicians_and_revocation_status(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-004"
        )

        revocation, error = revoke_retained_technician_access(
            admin=admin,
            ticket_id=ticket.id,
            technician_id=tech1.id,
            reason="Access no longer required.",
        )

        assert error is None
        assert revocation is not None

        retained, error = list_retained_technicians_for_ticket(
            admin=admin,
            ticket_id=ticket.id,
        )

        assert error is None

        by_technician_id = {
            item["technician"].id: item
            for item in retained
        }

        assert tech1.id in by_technician_id
        assert tech2.id not in by_technician_id

        former_technician = by_technician_id[tech1.id]

        assert former_technician["is_revoked"] is True
        assert former_technician["is_current_assignee"] is False
        assert former_technician["revocation"].reason == (
            "Access no longer required."
        )


def test_retained_technician_discussion_and_attachment_access(app, tmp_path):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-005"
        )

        ticket_id = ticket.id
        tech1_id = tech1.id

        app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")

    client = _login_client(app, "tech1@test.local")

    # Former technician can still open the ticket.
    response = client.get(f"/tickets/{ticket_id}")

    assert response.status_code == 200

    # Former technician can add a public comment.
    response = client.post(
        f"/tickets/{ticket_id}/comments",
        data={
            "comment": "Following up on my previous work.",
            "visibility": "PUBLIC",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        comment = Comment.query.filter_by(
            ticket_id=ticket_id,
            user_id=tech1_id,
        ).one()

        assert comment.comment == "Following up on my previous work."
        assert comment.visibility == "PUBLIC"

    # Former technician can upload an attachment.
    response = client.post(
        f"/tickets/{ticket_id}/attachments",
        data={
            "attachment": (
                io.BytesIO(b"\x89PNG\r\n\x1a\nretained access test file"),
                "retained.png",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302

    with app.app_context():
        attachment = Attachment.query.filter_by(
            ticket_id=ticket_id,
            uploaded_by=tech1.id,
        ).one()

        attachment_id = attachment.id

    # Former technician can download the uploaded attachment.
    response = client.get(
        f"/tickets/{ticket_id}/attachments/{attachment_id}/download"
    )

    assert response.status_code == 200
    assert response.data == b"\x89PNG\r\n\x1a\nretained access test file"

    # Revoke retained access.
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()

        revocation, error = revoke_retained_technician_access(
            admin=admin,
            ticket_id=ticket_id,
            technician_id=tech1.id,
            reason="Retained access is no longer required.",
        )

        assert error is None
        assert revocation is not None

    # The former technician can no longer view the ticket.
    response = client.get(f"/tickets/{ticket_id}")

    assert response.status_code == 302

    # The former technician cannot add another comment.
    response = client.post(
        f"/tickets/{ticket_id}/comments",
        data={
            "comment": "This should be rejected.",
            "visibility": "PUBLIC",
        },
    )

    assert response.status_code == 302

    # The former technician cannot upload another attachment.
    response = client.post(
        f"/tickets/{ticket_id}/attachments",
        data={
            "attachment": (
                io.BytesIO(b"unauthorized upload"),
                "blocked.txt",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302

    # The former technician cannot download an existing attachment.
    response = client.get(
        f"/tickets/{ticket_id}/attachments/{attachment_id}/download"
    )

    assert response.status_code == 302

    with app.app_context():
        comments = Comment.query.filter_by(
            ticket_id=ticket_id,
            user_id=tech1.id,
        ).all()

        attachments = Attachment.query.filter_by(
            ticket_id=ticket_id,
            uploaded_by=tech1.id,
        ).all()

        # Only the original permitted comment and attachment remain.
        assert len(comments) == 1
        assert len(attachments) == 1


def test_inactive_former_technician_receives_no_comment_notification(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin, tech1, tech2, "RET-006"
        )

        ticket_id = ticket.id
        former_technician_id = tech1.id

        tech1.is_active = False
        db.session.commit()

    client = _login_client(app, "tech2@test.local")

    response = client.post(
        f"/tickets/{ticket_id}/comments",
        data={
            "comment": "Ticket progress update.",
            "visibility": "PUBLIC",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        notification = Notification.query.filter_by(
            ticket_id=ticket_id,
            user_id=former_technician_id,
        ).first()

        assert notification is None


def test_attachment_upload_updates_ticket_timestamp(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()

        ticket = Ticket(
            ticket_reference="RET-007",
            title="Attachment timestamp test",
            description="Testing attachment timestamp updates.",
            category="Hardware",
            created_by=admin.id,
            assigned_to=tech1.id,
            status="IN_PROGRESS",
        )

        old_timestamp = datetime(2000, 1, 1, tzinfo=timezone.utc)
        ticket.updated_at = old_timestamp

        db.session.add(ticket)
        db.session.commit()

        ticket_id = ticket.id

    client = _login_client(app, "tech1@test.local")

    response = client.post(
        f"/tickets/{ticket_id}/attachments",
        data={
            "attachment": (
                io.BytesIO(b"\x89PNG\r\n\x1a\ntimestamp test"),
                "timestamp.png",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302

    with app.app_context():
        ticket = db.session.get(Ticket, ticket_id)

        assert ticket.updated_at.replace(tzinfo=timezone.utc) > old_timestamp


def test_failed_attachment_commit_removes_saved_file(
    app, tmp_path, monkeypatch
):
    upload_dir = tmp_path / "uploads"
    app.config["UPLOAD_FOLDER"] = str(upload_dir)

    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()

        ticket = Ticket(
            ticket_reference="RET-008",
            title="Attachment rollback test",
            description="Testing cleanup after failed persistence.",
            category="Hardware",
            created_by=admin.id,
            assigned_to=tech1.id,
            status="IN_PROGRESS",
        )

        db.session.add(ticket)
        db.session.commit()
        ticket_id = ticket.id

    client = _login_client(app, "tech1@test.local")

    def fail_commit():
        raise RuntimeError("Simulated database failure")

    monkeypatch.setattr(db.session, "commit", fail_commit)

    with pytest.raises(RuntimeError, match="Simulated database failure"):
        client.post(
            f"/tickets/{ticket_id}/attachments",
            data={
                "attachment": (
                    io.BytesIO(b"this upload must be cleaned up"),
                    "rollback.txt",
                )
            },
            content_type="multipart/form-data",
        )

    assert not list(upload_dir.glob("*"))

    with app.app_context():
        attachment = Attachment.query.filter_by(
            ticket_id=ticket_id,
            filename="rollback.txt",
        ).first()

        assert attachment is None


def test_admin_can_revoke_retained_access_through_http_route(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin,
            tech1,
            tech2,
            "HTTP-REV-001",
        )

        ticket_id = ticket.id
        tech1_id = tech1.id

    client = _login_client(app, "admin@test.local")
    reason = "Former technician no longer requires ticket access."

    response = client.post(
        f"/admin/tickets/{ticket_id}/technicians/{tech1_id}/revoke",
        data={"reason": reason},
        follow_redirects=True,
    )

    assert response.status_code == 200

    with app.app_context():
        revocation = TicketAccessRevocation.query.filter_by(
            ticket_id=ticket_id,
            user_id=tech1_id,
        ).first()

        assert revocation is not None
        assert revocation.reason == reason

        audit = AuditLog.query.filter_by(
            action="TECHNICIAN_ACCESS_REVOKED",
            target_type="Ticket",
            target_id=ticket_id,
        ).first()

        assert audit is not None
        assert audit.reason == reason

        ticket = db.session.get(Ticket, ticket_id)
        former_technician = db.session.get(User, tech1_id)

        assert can_view_ticket(former_technician, ticket) is False


def test_admin_retained_access_route_rejects_empty_reason(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin,
            tech1,
            tech2,
            "HTTP-REV-002",
        )

        ticket_id = ticket.id
        tech1_id = tech1.id

    client = _login_client(app, "admin@test.local")

    response = client.post(
        f"/admin/tickets/{ticket_id}/technicians/{tech1_id}/revoke",
        data={"reason": "   "},
        follow_redirects=True,
    )

    assert response.status_code == 200

    with app.app_context():
        revocation = TicketAccessRevocation.query.filter_by(
            ticket_id=ticket_id,
            user_id=tech1_id,
        ).first()

        assert revocation is None

        audit = AuditLog.query.filter_by(
            action="TECHNICIAN_ACCESS_REVOKED",
            target_type="Ticket",
            target_id=ticket_id,
        ).first()

        assert audit is None


def test_non_admin_cannot_revoke_retained_technician_access(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin,
            tech1,
            tech2,
            "HTTP-REV-003",
        )

        ticket_id = ticket.id
        tech1_id = tech1.id

    client = _login_client(app, "tech1@test.local")

    response = client.post(
        f"/admin/tickets/{ticket_id}/technicians/{tech1_id}/revoke",
        data={"reason": "Unauthorized revocation attempt."},
    )

    assert response.status_code in (302, 403)

    with app.app_context():
        revocation = TicketAccessRevocation.query.filter_by(
            ticket_id=ticket_id,
            user_id=tech1_id,
        ).first()

        assert revocation is None

        audit = AuditLog.query.filter_by(
            action="TECHNICIAN_ACCESS_REVOKED",
            target_type="Ticket",
            target_id=ticket_id,
        ).first()

        assert audit is None


def test_admin_ticket_detail_displays_retained_technician_controls(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        tech1 = User.query.filter_by(email="tech1@test.local").first()
        tech2 = User.query.filter_by(email="tech2@test.local").first()

        ticket = _create_reassigned_ticket(
            admin,
            tech1,
            tech2,
            "HTTP-REV-004",
        )

        ticket_id = ticket.id
        tech1_id = tech1.id

    client = _login_client(app, "admin@test.local")

    response = client.get(f"/tickets/{ticket_id}")

    assert response.status_code == 200

    html = response.get_data(as_text=True)

    assert "Retained Technician Access" in html
    assert "Tech One" in html
    assert "Retained" in html
    assert (
        f"/admin/tickets/{ticket_id}/technicians/{tech1_id}/revoke"
        in html
    )
    assert "Revoke Access" in html
