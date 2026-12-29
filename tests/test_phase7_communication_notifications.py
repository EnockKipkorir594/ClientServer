import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app import create_app
from app.auth.services import create_server_session
from app.communications.services import (
    MAX_COMMENT_LENGTH,
    add_comment,
    get_comment_for_user,
    visible_comments_for_user,
)
from app.config import Config
from app.extensions import db
from app.models import (
    AssignmentHistory,
    AuditLog,
    Comment,
    Notification,
    Ticket,
    TicketAccessRevocation,
    User,
)
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER
from app.services.status_workflows import (
    archive_ticket,
    assign_ticket,
    claim_ticket,
    process_resolution_decision,
    update_ticket_status,
)
from app.tickets.services import create_ticket_submission


def _make_user(email: str, role: str, full_name: str, is_active: bool = True) -> User:
    user = User(
        full_name=full_name,
        email=email,
        password_hash=generate_password_hash("Password123!"),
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


def _setup_ticket_with_retained_and_revoked_techs():
    """Create a ticket with requester, current tech, retained tech, revoked tech, inactive tech, and 2 admins."""
    admin1 = User.query.filter_by(email="admin@test.local").first()
    admin2 = _make_user("admin2@test.local", ROLE_ADMIN, "Admin Two")
    tech1 = User.query.filter_by(email="tech1@test.local").first()  # will be revoked
    tech2 = User.query.filter_by(email="tech2@test.local").first()  # will be retained
    tech3 = _make_user("tech3@test.local", ROLE_TECHNICIAN, "Tech Three")  # current assignee
    tech_inactive = _make_user("tech_off@test.local", ROLE_TECHNICIAN, "Tech Inactive", is_active=False)
    requester = _make_user("req@test.local", ROLE_USER, "Requester One")

    ticket, error = create_ticket_submission(
        requester=requester,
        title="Email client sync failures",
        description="Desktop Outlook clients fail to sync mailboxes since morning.",
        category="Email and Collaboration",
    )
    assert error is None

    ok, _ = claim_ticket(ticket, tech1)
    assert ok
    ok, _ = assign_ticket(ticket, admin1, tech2.id, explanation="Reassign to tech2")
    assert ok
    ok, _ = assign_ticket(ticket, admin1, tech3.id, explanation="Reassign to tech3")
    assert ok

    # Record tech_inactive as a former tech to ensure inactive users never receive notifications.
    db.session.add(
        AssignmentHistory(
            ticket_id=ticket.id,
            changed_by=admin1.id,
            from_technician_id=tech_inactive.id,
            to_technician_id=tech3.id,
            action_type="REASSIGNED",
            reason="Historical inactive tech",
        )
    )
    # Revoke tech1's retained access.
    db.session.add(
        TicketAccessRevocation(
            ticket_id=ticket.id,
            user_id=tech1.id,
            revoked_by=admin1.id,
            reason="Moved off ticket",
        )
    )
    db.session.commit()

    # Clear workflow notifications so assertions focus purely on comment routing.
    Notification.query.filter_by(ticket_id=ticket.id).delete()
    db.session.commit()

    return {
        "ticket": ticket,
        "admin1": admin1,
        "admin2": admin2,
        "revoked_tech": tech1,
        "retained_tech": tech2,
        "current_tech": tech3,
        "inactive_tech": tech_inactive,
        "requester": requester,
    }


def _notified_user_ids(ticket_id: int, notification_type: str) -> set[int]:
    return {
        row.user_id
        for row in Notification.query.filter_by(
            ticket_id=ticket_id,
            notification_type=notification_type,
        ).all()
    }


def test_public_comment_notification_routing_matrix(app):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]

        # 1. Requester posts PUBLIC comment -> current technician and admins (not retained techs)
        comment, err = add_comment(ticket, ctx["requester"], "Any update on this?")
        assert err is None and comment.visibility == "PUBLIC"
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["current_tech"].id,
            ctx["admin1"].id,
            ctx["admin2"].id,
        }

        Notification.query.filter_by(ticket_id=ticket.id).delete()
        db.session.commit()

        # 2. Current technician posts PUBLIC comment -> requester and admins (not retained techs)
        _, err = add_comment(ticket, ctx["current_tech"], "Checking Exchange logs.", "PUBLIC")
        assert err is None
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["requester"].id,
            ctx["admin1"].id,
            ctx["admin2"].id,
        }

        Notification.query.filter_by(ticket_id=ticket.id).delete()
        db.session.commit()

        # 3. Retained previous technician posts PUBLIC comment -> requester, current, admins
        _, err = add_comment(ticket, ctx["retained_tech"], "I saw a similar cert issue last week.", "PUBLIC")
        assert err is None
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["requester"].id,
            ctx["current_tech"].id,
            ctx["admin1"].id,
            ctx["admin2"].id,
        }

        Notification.query.filter_by(ticket_id=ticket.id).delete()
        db.session.commit()

        # 4. Administrator posts PUBLIC comment -> requester and relevant technicians only
        _, err = add_comment(ticket, ctx["admin1"], "Escalated to messaging team.", "PUBLIC")
        assert err is None
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["requester"].id,
            ctx["current_tech"].id,
            ctx["retained_tech"].id,
        }


def test_internal_note_routing_and_strict_privacy(app):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]
        ticket_id = ticket.id
        req_id = ctx["requester"].id
        retained_id = ctx["retained_tech"].id
        revoked_id = ctx["revoked_tech"].id
        admin1_id = ctx["admin1"].id
        admin2_id = ctx["admin2"].id
        secret = "TOP_SECRET_SMTP_CREDS_XYZ_987"

        note, err = add_comment(ticket, ctx["current_tech"], secret, "INTERNAL")
        assert err is None
        assert note.visibility == "INTERNAL"

        # Current tech excluded; requester, revoked tech, inactive tech excluded;
        # retained tech and active admins notified.
        assert _notified_user_ids(ticket_id, "INTERNAL_NOTE") == {
            retained_id,
            admin1_id,
            admin2_id,
        }

        # Secret note text must never appear in notifications or audit logs.
        all_notifs = Notification.query.filter_by(ticket_id=ticket_id).all()
        assert all_notifs
        for notif in all_notifs:
            assert secret not in notif.message

        audit_entry = AuditLog.query.filter_by(
            action="INTERNAL_NOTE_ADDED",
            target_id=ticket_id,
        ).first()
        assert audit_entry is not None
        assert secret not in str(audit_entry.new_values or "")
        assert secret not in (audit_entry.details or "")

        # Service-level visibility helpers block requester and revoked tech.
        assert get_comment_for_user(ctx["requester"], ticket, note.id) is None
        assert get_comment_for_user(ctx["revoked_tech"], ticket, note.id) is None
        assert get_comment_for_user(ctx["retained_tech"], ticket, note.id) is not None
        assert note not in visible_comments_for_user(ctx["requester"], ticket)

    # HTTP checks for requester and retained tech
    req_client = _login_client(app, req_id)
    assert secret not in req_client.get(f"/tickets/{ticket_id}").get_data(as_text=True)
    assert secret not in req_client.get("/notifications").get_data(as_text=True)
    req_json = req_client.get("/notifications", headers={"Accept": "application/json"})
    assert req_json.status_code == 200
    assert req_json.get_json()["notifications"] == []

    retained_client = _login_client(app, retained_id)
    assert secret in retained_client.get(f"/tickets/{ticket_id}").get_data(as_text=True)
    retained_notif_html = retained_client.get("/notifications").get_data(as_text=True)
    assert "New internal note" in retained_notif_html
    assert secret not in retained_notif_html

    revoked_client = _login_client(app, revoked_id)
    assert revoked_client.get("/notifications").get_data(as_text=True).find("New internal note") == -1


def test_comment_validation_spoofing_and_lifecycle_guards(app):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]

        # Requester cannot spoof INTERNAL visibility.
        comment, err = add_comment(ticket, ctx["requester"], "Trying internal", "INTERNAL")
        assert err is None
        assert comment.visibility == "PUBLIC"

        # Staff typo in visibility must fail instead of silently posting PUBLIC.
        bad_vis, err = add_comment(ticket, ctx["current_tech"], "Typo note", "INTERNL")
        assert bad_vis is None
        assert "visibility" in err.lower()

        # Empty and over-length comments rejected.
        assert add_comment(ticket, ctx["requester"], "   ")[0] is None
        assert add_comment(ticket, ctx["requester"], "x" * (MAX_COMMENT_LENGTH + 1))[0] is None

        # Revoked former tech cannot comment.
        assert add_comment(ticket, ctx["revoked_tech"], "Should be blocked")[0] is None

        # Unassigned ticket cannot be commented on by technician before claiming.
        open_ticket, _ = create_ticket_submission(
            requester=ctx["requester"],
            title="Monitor flickering on desk 12",
            description="External monitor flickers every few seconds over HDMI.",
            category="Hardware",
        )
        assert add_comment(open_ticket, ctx["current_tech"], "Before claim")[0] is None

        # Closed and archived tickets block new comments.
        ok, _ = update_ticket_status(ticket, ctx["current_tech"], "RESOLVED", resolution="Fixed sync.")
        assert ok
        ok, _ = process_resolution_decision(ticket, ctx["requester"], "confirm")
        assert ok
        assert ticket.status == "CLOSED"
        assert add_comment(ticket, ctx["requester"], "After close")[0] is None
        assert add_comment(ticket, ctx["admin1"], "Admin after close", "INTERNAL")[0] is None

        ok, _ = archive_ticket(ticket, ctx["admin1"], reason="Old resolved ticket")
        assert ok
        assert add_comment(ticket, ctx["admin1"], "After archive", "PUBLIC")[0] is None


def test_notification_read_unread_filtering_permissions_and_json_api(app):
    with app.app_context():
        admin = User.query.filter_by(email="admin@test.local").first()
        req1 = _make_user("notif1@test.local", ROLE_USER, "Notif User One")
        req2 = _make_user("notif2@test.local", ROLE_USER, "Notif User Two")
        ticket, _ = create_ticket_submission(
            requester=req1,
            title="Printer queue stuck",
            description="Floor 3 network printer keeps jobs in spooling state.",
            category="Printers and Peripherals",
        )
        n1 = Notification(
            user_id=req1.id,
            ticket_id=ticket.id,
            notification_type="PUBLIC_COMMENT",
            message="Unread notification one",
            is_read=False,
        )
        n2 = Notification(
            user_id=req1.id,
            ticket_id=ticket.id,
            notification_type="GENERAL",
            message="Unread notification two",
            is_read=False,
        )
        n_other = Notification(
            user_id=req2.id,
            ticket_id=None,
            notification_type="GENERAL",
            message="Private to user two",
            is_read=False,
        )
        db.session.add_all([n1, n2, n_other])
        db.session.commit()
        req1_id, req2_id = req1.id, req2.id
        n1_id, n2_id, n_other_id = n1.id, n2.id, n_other.id
        ticket_ref = ticket.ticket_reference
        admin_id = admin.id

    # Unauthenticated requests rejected.
    anon = app.test_client()
    assert anon.get("/notifications").status_code == 302
    assert anon.get("/notifications", headers={"Accept": "application/json"}).status_code == 401
    assert anon.get("/notifications/unread-count").status_code == 401

    client1 = _login_client(app, req1_id)

    # HTML list includes badge, ticket reference, and both unread items.
    page = client1.get("/notifications")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Unread notification one" in html
    assert "Unread notification two" in html
    assert "Private to user two" not in html
    assert ticket_ref in html
    assert "2 unread" in html

    # Unread count endpoint
    count_resp = client1.get("/notifications/unread-count")
    assert count_resp.status_code == 200
    assert count_resp.get_json() == {"unread_count": 2}

    # Cross-user mark-read blocked (JSON 403 and HTML redirect leaving unread).
    cross_json = client1.post(
        f"/notifications/{n_other_id}/read",
        headers={"Accept": "application/json"},
    )
    assert cross_json.status_code == 403

    cross_html = client1.post(f"/notifications/{n_other_id}/read", follow_redirects=True)
    assert cross_html.status_code == 200
    assert "cannot modify another user" in cross_html.get_data(as_text=True).lower()

    # Admin also cannot mark another user's notification read.
    admin_client = _login_client(app, admin_id)
    assert (
        admin_client.post(
            f"/notifications/{n_other_id}/read",
            headers={"Accept": "application/json"},
        ).status_code
        == 403
    )

    # Non-existent notification returns 404.
    assert (
        client1.post("/notifications/999999/read", headers={"Accept": "application/json"}).status_code
        == 404
    )

    # Mark single notification read (idempotent read_at).
    read_resp = client1.post(
        f"/notifications/{n1_id}/read",
        headers={"Accept": "application/json"},
    )
    assert read_resp.status_code == 200
    payload = read_resp.get_json()
    assert payload["unread_count"] == 1
    assert payload["notification"]["is_read"] is True
    first_read_at = payload["notification"]["read_at"]
    assert first_read_at is not None

    read_again = client1.post(
        f"/notifications/{n1_id}/read",
        headers={"Accept": "application/json"},
    )
    assert read_again.status_code == 200
    assert read_again.get_json()["notification"]["read_at"] == first_read_at

    # Unread filter hides n1 and keeps n2.
    unread_json = client1.get(
        "/notifications?filter=unread",
        headers={"Accept": "application/json"},
    ).get_json()
    assert [item["id"] for item in unread_json["notifications"]] == [n2_id]

    # Mark all read only updates req1's notifications.
    mark_all_resp = client1.post(
        "/notifications/read-all",
        headers={"Accept": "application/json"},
    )
    assert mark_all_resp.status_code == 200
    assert mark_all_resp.get_json() == {"updated_count": 1, "unread_count": 0}

    with app.app_context():
        assert db.session.get(Notification, n2_id).is_read is True
        assert db.session.get(Notification, n_other_id).is_read is False


def test_comment_commit_failure_rolls_back_notifications_and_audit(app, monkeypatch):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]
        ticket_id = ticket.id

        def boom():
            raise RuntimeError("Simulated DB error")

        monkeypatch.setattr(db.session, "commit", boom)
        with pytest.raises(RuntimeError, match="Simulated DB error"):
            add_comment(ticket, ctx["requester"], "Should roll back completely", "PUBLIC")

        monkeypatch.undo()
        assert Comment.query.filter_by(ticket_id=ticket_id).count() == 0
        assert Notification.query.filter_by(ticket_id=ticket_id).count() == 0
        assert AuditLog.query.filter_by(action="COMMENT_ADDED", target_id=ticket_id).count() == 0


def test_notification_routes_enforce_csrf_when_enabled(tmp_path):
    db_file = tmp_path / "csrf_phase7.db"

    class CsrfConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = True
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"

    csrf_app = create_app(CsrfConfig)
    with csrf_app.app_context():
        db.create_all()
        user = _make_user("csrf@test.local", ROLE_USER, "CSRF User")
        notif = Notification(
            user_id=user.id,
            ticket_id=None,
            notification_type="GENERAL",
            message="CSRF test notification",
            is_read=False,
        )
        db.session.add(notif)
        db.session.commit()
        user_id, notif_id = user.id, notif.id

    client = _login_client(csrf_app, user_id)
    assert client.post(f"/notifications/{notif_id}/read").status_code == 400
    assert client.post("/notifications/read-all").status_code == 400

    with csrf_app.app_context():
        assert db.session.get(Notification, notif_id).is_read is False
        db.session.remove()
        db.engine.dispose()


def test_legacy_ticket_service_add_comment_delegates_phase7_guarantees(app):
    from app.services.ticket_service import add_comment as legacy_add_comment

    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]

        # Rejects oversized comments
        comment, err, code = legacy_add_comment(
            ctx["requester"],
            ticket.id,
            "x" * (MAX_COMMENT_LENGTH + 1),
        )
        assert comment is None
        assert err is not None
        assert code == 400

        # Enforces visibility validation for staff
        comment, err, code = legacy_add_comment(
            ctx["current_tech"],
            ticket.id,
            "Invalid vis",
            visibility="SECRET",
        )
        assert comment is None
        assert err == "Invalid comment visibility selected."
        assert code == 400

        # Valid comment creates notifications and audit event
        comment, err, code = legacy_add_comment(
            ctx["requester"],
            ticket.id,
            "Legacy path public comment",
        )
        assert err is None
        assert code == 201
        assert comment.visibility == "PUBLIC"
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["current_tech"].id,
            ctx["admin1"].id,
            ctx["admin2"].id,
        }
        audit = (
            AuditLog.query.filter_by(target_id=ticket.id, action="COMMENT_ADDED")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert audit is not None


def test_admin_ticket_detail_omits_unsupported_close_override(app):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        admin_id = ctx["admin1"].id
        ticket_id = ctx["ticket"].id

    client = _login_client(app, admin_id)
    resp = client.get(f"/tickets/{ticket_id}")
    assert resp.status_code == 200
    assert b"Admin Close Override" not in resp.data


def test_comment_visibility_check_constraint_and_phase7_migration_roundtrip(tmp_path):
    db_file = tmp_path / "migrate_phase7.db"

    class MigConfig(Config):
        TESTING = True
        WTF_CSRF_ENABLED = False
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"

    mig_app = create_app(MigConfig)
    with mig_app.app_context():
        upgrade(revision="head")

        # Insert invalid visibility directly to verify SQLite CHECK constraint.
        user = _make_user("ck@test.local", ROLE_USER, "Check User")
        ticket, _ = create_ticket_submission(
            requester=user,
            title="Constraint check ticket",
            description="Testing SQLite comment visibility constraint.",
            category="Other",
        )
        with pytest.raises(IntegrityError):
            db.session.execute(
                text(
                    "INSERT INTO comments (ticket_id, user_id, comment, visibility, created_at) "
                    "VALUES (:tid, :uid, 'bad', 'SECRET', CURRENT_TIMESTAMP)"
                ),
                {"tid": ticket.id, "uid": user.id},
            )
            db.session.flush()
        db.session.rollback()

        # Downgrade to c4e81b7a2d90 removes Phase 7 schema additions cleanly.
        downgrade(revision="c4e81b7a2d90")
        notif_cols_after_down = {c["name"] for c in inspect(db.engine).get_columns("notifications")}
        assert "read_at" not in notif_cols_after_down
        assert "notification_type" not in notif_cols_after_down

        # Re-upgrade restores head cleanly.
        upgrade(revision="head")
        notif_cols_after_up = {c["name"] for c in inspect(db.engine).get_columns("notifications")}
        assert {"read_at", "notification_type"}.issubset(notif_cols_after_up)

        db.session.remove()
        db.engine.dispose()


def test_legacy_ticket_service_add_comment_delegates_phase7_guarantees(app):
    from app.services.ticket_service import add_comment as legacy_add_comment

    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        ticket = ctx["ticket"]

        # Rejects oversized comments
        comment, err, code = legacy_add_comment(
            ctx["requester"],
            ticket.id,
            "x" * (MAX_COMMENT_LENGTH + 1),
        )
        assert comment is None
        assert err is not None
        assert code == 400

        # Enforces visibility validation for staff
        comment, err, code = legacy_add_comment(
            ctx["current_tech"],
            ticket.id,
            "Invalid vis",
            visibility="SECRET",
        )
        assert comment is None
        assert err == "Invalid comment visibility selected."
        assert code == 400

        # Valid comment creates notifications and audit event
        comment, err, code = legacy_add_comment(
            ctx["requester"],
            ticket.id,
            "Legacy path public comment",
        )
        assert err is None
        assert code == 201
        assert comment.visibility == "PUBLIC"
        assert _notified_user_ids(ticket.id, "PUBLIC_COMMENT") == {
            ctx["current_tech"].id,
            ctx["admin1"].id,
            ctx["admin2"].id,
        }
        audit = (
            AuditLog.query.filter_by(target_id=ticket.id, action="COMMENT_ADDED")
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert audit is not None


def test_admin_ticket_detail_omits_unsupported_close_override(app):
    with app.app_context():
        ctx = _setup_ticket_with_retained_and_revoked_techs()
        admin_id = ctx["admin1"].id
        ticket_id = ctx["ticket"].id

    client = _login_client(app, admin_id)
    resp = client.get(f"/tickets/{ticket_id}")
    assert resp.status_code == 200
    assert b"Admin Close Override" not in resp.data
