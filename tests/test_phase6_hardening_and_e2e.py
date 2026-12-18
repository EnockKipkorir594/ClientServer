import io

from app.extensions import db
from app.models import Comment, Notification, Ticket, User
from app.models.attachment import Attachment
from app.services.status_workflows import claim_ticket
from tests.conftest import post_form, register_user
from tests.test_phase5_workflow_admin import _assert_ok, _login_client


def test_attachment_max_five_signature_validation_and_staging_cleanup(app, tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    app.config["UPLOAD_FOLDER"] = str(upload_dir)

    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "Phase6 Req", "p6req@test.local", "Phase6Pass123!"),
        "register phase6 requester",
    )
    req_client = _login_client(app, "p6req@test.local")

    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Attachment cap and signature check",
            "description": "Testing max 5 attachments and real PNG signatures.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create ticket")

    with app.app_context():
        ticket_id = Ticket.query.filter_by(title="Attachment cap and signature check").first().id

    # Reject spoofed file signature (claims .png but contains plain text)
    spoof_resp = req_client.post(
        f"/tickets/{ticket_id}/attachments",
        data={"attachment": (io.BytesIO(b"not a real png"), "fake.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    _assert_ok(spoof_resp, "post spoofed png")
    assert "does not match its declared format" in spoof_resp.get_data(as_text=True)

    # No staged .tmp_ files should remain after rejection
    assert list(tmp_path.glob(".tmp_*")) == []

    # Upload 5 valid PNGs
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    for idx in range(5):
        resp = req_client.post(
            f"/tickets/{ticket_id}/attachments",
            data={"attachment": (io.BytesIO(png_bytes), f"shot_{idx}.png")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        _assert_ok(resp, f"upload png {idx}")

    # 6th attachment must be rejected
    sixth_resp = req_client.post(
        f"/tickets/{ticket_id}/attachments",
        data={"attachment": (io.BytesIO(png_bytes), "shot_5.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    _assert_ok(sixth_resp, "post 6th attachment")
    assert "Maximum of 5 attachments per ticket reached" in sixth_resp.get_data(as_text=True)

    with app.app_context():
        assert Attachment.query.filter_by(ticket_id=ticket_id).count() == 5


def test_internal_note_privacy_and_notification_read_state(app):
    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "Notif Req", "p6_notifreq@test.local", "NotifPass123!"),
        "register requester",
    )
    req_client = _login_client(app, "p6_notifreq@test.local")

    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Internal note privacy ticket",
            "description": "Checking internal note isolation and notification read state.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create ticket")

    with app.app_context():
        ticket = Ticket.query.filter_by(title="Internal note privacy ticket").first()
        assert ticket is not None
        ticket_id = ticket.id
        admin = User.query.filter_by(email="admin@test.local").first()
        req_user = User.query.filter_by(email="p6_notifreq@test.local").first()

        secret_note = "INTERNAL_SECRET_DIAGNOSTIC_TOKEN_999"
        db.session.add(
            Comment(
                ticket_id=ticket.id,
                user_id=admin.id,
                comment=secret_note,
                visibility="INTERNAL",
            )
        )
        db.session.add(
            Notification(
                user_id=admin.id,
                ticket_id=ticket.id,
                message="New internal note on ticket.",
            )
        )
        db.session.add(
            Notification(
                user_id=req_user.id,
                ticket_id=ticket.id,
                message="Your ticket is being reviewed.",
            )
        )
        db.session.commit()

    # Requester must never see internal note text on ticket detail or notifications
    detail_resp = req_client.get(f"/tickets/{ticket_id}")
    _assert_ok(detail_resp, "view ticket as requester")
    assert "INTERNAL_SECRET_DIAGNOSTIC_TOKEN_999" not in detail_resp.get_data(as_text=True)

    notif_resp = req_client.get("/notifications")
    _assert_ok(notif_resp, "view notifications")
    notif_html = notif_resp.get_data(as_text=True)
    assert "Your ticket is being reviewed." in notif_html
    assert "INTERNAL_SECRET_DIAGNOSTIC_TOKEN_999" not in notif_html

    with app.app_context():
        req_user = User.query.filter_by(email="p6_notifreq@test.local").first()
        notif = Notification.query.filter_by(user_id=req_user.id).first()
        assert notif.is_read is False
        assert notif.read_at is None
        notif_id = notif.id

    mark_resp = req_client.post(
        f"/notifications/{notif_id}/read",
        follow_redirects=True,
    )
    _assert_ok(mark_resp, "mark notification read")

    with app.app_context():
        updated = db.session.get(Notification, notif_id)
        assert updated.is_read is True
        assert updated.read_at is not None


def test_atomic_claim_rejects_second_technician(app):
    with app.app_context():
        tech1 = User(
            full_name="Tech One",
            email="p6_tech1@test.local",
            password_hash="x",
            role="TECHNICIAN",
            is_active=True,
        )
        tech2 = User(
            full_name="Tech Two",
            email="p6_tech2@test.local",
            password_hash="x",
            role="TECHNICIAN",
            is_active=True,
        )
        db.session.add_all([tech1, tech2])
        db.session.commit()

    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "Claim Req", "p6_claimreq@test.local", "ClaimPass123!"),
        "register requester",
    )
    req_client = _login_client(app, "p6_claimreq@test.local")
    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Single claim ticket",
            "description": "Only one technician should claim this.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create claim ticket")

    with app.app_context():
        ticket = Ticket.query.filter_by(title="Single claim ticket").first()
        assert ticket is not None
        t1 = User.query.filter_by(email="p6_tech1@test.local").first()
        t2 = User.query.filter_by(email="p6_tech2@test.local").first()

        ok1, _ = claim_ticket(ticket, t1)
        db.session.commit()
        ok2, _ = claim_ticket(ticket, t2)
        db.session.commit()

        assert ok1 is True
        assert ok2 is False
        assert db.session.get(Ticket, ticket.id).assigned_to == t1.id


def test_exact_ten_megabyte_png_and_startup_orphan_reconciliation(app, tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    app.config["UPLOAD_FOLDER"] = str(upload_dir)

    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "TenMB Req", "p6_10mb@test.local", "TenMBPass123!"),
        "register 10mb requester",
    )
    req_client = _login_client(app, "p6_10mb@test.local")

    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Exact 10MB attachment check",
            "description": "Verifying exact 10MB PNG is accepted and orphans are cleaned on startup.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create 10mb ticket")

    with app.app_context():
        ticket_id = Ticket.query.filter_by(title="Exact 10MB attachment check").first().id

    exact_10mb = 10 * 1024 * 1024
    png_header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    exact_payload = png_header + (b"\x00" * (exact_10mb - len(png_header)))
    assert len(exact_payload) == exact_10mb

    resp = req_client.post(
        f"/tickets/{ticket_id}/attachments",
        data={"attachment": (io.BytesIO(exact_payload), "exact_10mb.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    _assert_ok(resp, "upload exact 10mb png")
    assert "exact_10mb.png" in resp.get_data(as_text=True)

    # Plant a staged file and an unreferenced orphan file, then run startup reconciliation
    stale_tmp = upload_dir / ".tmp_crashed_upload.png"
    orphan_file = upload_dir / "orphan_unreferenced.png"
    stale_tmp.write_bytes(b"stale")
    orphan_file.write_bytes(png_header)

    from app.tickets.routes import reconcile_attachment_storage

    reconcile_attachment_storage(app)

    assert not stale_tmp.exists()
    assert not orphan_file.exists()
    with app.app_context():
        att = Attachment.query.filter_by(ticket_id=ticket_id, filename="exact_10mb.png").first()
        assert att is not None
        assert att.file_size == exact_10mb
        assert (upload_dir / att.storage_path).exists()


def test_concurrent_uploads_respect_max_five_attachment_limit(app, tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    app.config["UPLOAD_FOLDER"] = str(upload_dir)

    reg_client = app.test_client()
    _assert_ok(
        register_user(reg_client, "Race Req", "p6_race@test.local", "RacePass123!"),
        "register race requester",
    )
    req_client = _login_client(app, "p6_race@test.local")

    created = post_form(
        req_client,
        "/tickets/new",
        "/tickets",
        {
            "title": "Concurrent attachment race test",
            "description": "Pre-populating 4 attachments before concurrent uploads.",
            "category": "Software",
            "priority": "MEDIUM",
        },
    )
    _assert_ok(created, "create race ticket")

    with app.app_context():
        ticket_id = Ticket.query.filter_by(title="Concurrent attachment race test").first().id

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    for idx in range(4):
        r = req_client.post(
            f"/tickets/{ticket_id}/attachments",
            data={"attachment": (io.BytesIO(png_bytes), f"base_{idx}.png")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        _assert_ok(r, f"upload base {idx}")

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    clients = [_login_client(app, "p6_race@test.local") for _ in range(4)]
    barrier = Barrier(len(clients))

    def _upload_worker(idx: int):
        client = clients[idx]
        barrier.wait()
        return client.post(
            f"/tickets/{ticket_id}/attachments",
            data={"attachment": (io.BytesIO(png_bytes), f"race_{idx}.png")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        responses = list(pool.map(_upload_worker, range(len(clients))))

    for idx, resp in enumerate(responses):
        _assert_ok(resp, f"concurrent upload {idx}")

    with app.app_context():
        assert Attachment.query.filter_by(ticket_id=ticket_id).count() == 5
