import os
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, send_from_directory, url_for
from werkzeug.utils import secure_filename
from app.models.ticket import utc_now

from app.extensions import db
from app.models import (
    AssignmentHistory,
    Category,
    Comment,
    Notification,
    Ticket,
    TicketAccessRevocation,
    User,
)
from app.models.attachment import Attachment
from app.services.permissions import (
    ROLE_ADMIN,
    ROLE_TECHNICIAN,
    ROLE_USER,
    can_view_ticket,
    login_required,
    roles_required,
)
from app.services.status_workflows import (
    archive_ticket,
    assign_ticket,
    claim_ticket,
    process_resolution_decision,
    reopen_closed_ticket,
    restore_ticket,
    update_ticket_status,
)
from app.services.technician_service import (
    list_retained_technicians_for_ticket,
)
from app.tickets.forms import PRIORITIES, STATUSES
from app.tickets.services import create_ticket_submission, list_tickets_for_actor

tickets_bp = Blueprint("tickets", __name__, url_prefix="/tickets")


def _can_comment(user: User, ticket: Ticket) -> bool:
    if not user or not getattr(user, "is_active", False):
        return False

    if ticket.status == "CLOSED" or getattr(ticket, "is_archived", False):
        return False

    if user.role == ROLE_ADMIN:
        return True

    if user.role == ROLE_USER:
        return can_view_ticket(user, ticket)

    if user.role != ROLE_TECHNICIAN:
        return False

    # Current assignment always permits commenting.
    if ticket.assigned_to == user.id:
        return True

    # A technician without a persisted ticket cannot have retained access.
    if ticket.id is None:
        return False

    # Revocation blocks retained access.
    if (
        TicketAccessRevocation.query
        .filter_by(ticket_id=ticket.id, user_id=user.id)
        .first()
        is not None
    ):
        return False

    # Former technicians retain commenting access through assignment history.
    return (
        AssignmentHistory.query
        .filter_by(
            ticket_id=ticket.id,
            from_technician_id=user.id,
        )
        .first()
        is not None
    )


def _visible_comments_for(user: User, ticket: Ticket):
    if user.role == ROLE_USER:
        return [c for c in ticket.comments if (c.visibility or "PUBLIC") == "PUBLIC"]
    return list(ticket.comments)


@tickets_bp.get("")
@login_required
def list_tickets():
    include_archived = (
        g.current_user.role == ROLE_ADMIN and request.args.get("archived") == "1"
    )
    tickets = list_tickets_for_actor(
        actor=g.current_user,
        status=request.args.get("status"),
        priority=request.args.get("priority"),
        category=request.args.get("category"),
        query_text=request.args.get("q"),
        only_unassigned=request.args.get("unassigned") == "1",
        include_archived=include_archived,
    )
    technicians = (
        User.query.filter_by(role="TECHNICIAN", is_active=True)
        .order_by(User.full_name.asc())
        .all()
        if g.current_user.role == ROLE_ADMIN
        else []
    )
    return render_template(
        "tickets/list.html",
        tickets=tickets,
        categories=[
            category.name
            for category in Category.query.order_by(Category.name.asc()).all()
        ],
        priorities=PRIORITIES,
        statuses=STATUSES,
        technicians=technicians,
        user=g.current_user,
        include_archived=include_archived,
    )


@tickets_bp.get("/new")
@roles_required(ROLE_USER)
def new_ticket():
    return render_template(
        "tickets/new.html",
        categories=[
            category.name
            for category in Category.query.filter_by(is_active=True)
            .order_by(Category.name.asc())
            .all()
        ],
        priorities=PRIORITIES,
        user=g.current_user,
    )


@tickets_bp.post("")
@roles_required(ROLE_USER)
def create_ticket_post():
    ticket, error = create_ticket_submission(
        requester=g.current_user,
        title=request.form.get("title", ""),
        description=request.form.get("description", ""),
        category=request.form.get("category", ""),
        priority=None,
    )
    if error:
        flash(error, "error")
        return redirect(url_for("tickets.new_ticket"))

    flash(f"Ticket {ticket.ticket_reference} created.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.get("/<int:ticket_id>")
@login_required
def ticket_detail(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if not can_view_ticket(g.current_user, ticket):
        flash("You are not authorized to view this ticket.", "error")
        return redirect(url_for("tickets.list_tickets"))

    technicians = (
        User.query.filter_by(role="TECHNICIAN", is_active=True)
        .order_by(User.full_name.asc())
        .all()
        if g.current_user.role == ROLE_ADMIN
        else []
    )
    retained_technicians = []

    if g.current_user.role == ROLE_ADMIN:
        retained_technicians, error = list_retained_technicians_for_ticket(
            admin=g.current_user,
            ticket_id=ticket.id,
        )

        if error:
            flash(error, "error")
            return redirect(url_for("tickets.list_tickets"))
    return render_template(
        "tickets/detail.html",
        ticket=ticket,
        comments=_visible_comments_for(g.current_user, ticket),
        user=g.current_user,
        technicians=technicians,
        can_comment=_can_comment(g.current_user, ticket),
        retained_technicians=retained_technicians,
    )


@tickets_bp.post("/<int:ticket_id>/comments")
@login_required
def add_comment_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if not _can_comment(g.current_user, ticket):
        flash("You are not authorized to comment on this ticket.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    body = (request.form.get("comment") or "").strip()
    if not body:
        flash("Comment cannot be empty.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    raw_vis = (request.form.get("visibility") or "PUBLIC").strip().upper()
    if g.current_user.role == ROLE_USER:
        visibility = "PUBLIC"
    else:
        visibility = raw_vis if raw_vis in ("PUBLIC", "INTERNAL") else "PUBLIC"

    comment = Comment(
        ticket_id=ticket.id,
        user_id=g.current_user.id,
        comment=body,
        visibility=visibility,
    )
    db.session.add(comment)
    recipient_ids: set[int] = set()
    if visibility == "PUBLIC":
        if ticket.created_by != g.current_user.id:
            recipient_ids.add(ticket.created_by)
        if ticket.assigned_to and ticket.assigned_to != g.current_user.id:
            recipient_ids.add(ticket.assigned_to)
        previous_technician_ids = {
            row[0]
            for row in (
                db.session.query(AssignmentHistory.from_technician_id)
                .filter(
                    AssignmentHistory.ticket_id == ticket.id,
                    AssignmentHistory.from_technician_id.isnot(None),
                )
                .distinct()
                .all()
            )
        }

        revoked_technician_ids = {
            row[0]
            for row in (
                db.session.query(TicketAccessRevocation.user_id)
                .filter_by(ticket_id=ticket.id)
                .all()
            )
        }

        eligible_retained_ids = (
            previous_technician_ids - revoked_technician_ids
        )

        active_retained_technician_ids = {
            row[0]
            for row in (
                db.session.query(User.id)
                .filter(
                    User.id.in_(eligible_retained_ids),
                    User.role == ROLE_TECHNICIAN,
                    User.is_active.is_(True),
                )
                .all()
            )
        } if eligible_retained_ids else set()

        for technician_id in active_retained_technician_ids:
            if (
                technician_id != g.current_user.id
                and technician_id != ticket.assigned_to
            ):
                recipient_ids.add(technician_id)
    elif visibility == "INTERNAL":
        if ticket.assigned_to and ticket.assigned_to != g.current_user.id:
            recipient_ids.add(ticket.assigned_to)
        for admin_user in User.query.filter_by(role=ROLE_ADMIN, is_active=True).all():
            if admin_user.id != g.current_user.id:
                recipient_ids.add(admin_user.id)

    for uid in recipient_ids:
        db.session.add(
            Notification(
                user_id=uid,
                ticket_id=ticket.id,
                message=f"New {visibility.lower()} comment on ticket {ticket.ticket_reference}.",
            )
        )
    db.session.commit()
    flash("Comment added.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/claim")
@roles_required(ROLE_TECHNICIAN)
def claim_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    ok, message = claim_ticket(ticket=ticket, technician=g.current_user)
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/assign")
@roles_required(ROLE_ADMIN)
def assign_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    tech_id = request.form.get("technician_id", type=int)
    explanation = request.form.get("explanation", "")
    ok, message = assign_ticket(
        ticket=ticket,
        admin=g.current_user,
        technician_id=tech_id,
        explanation=explanation,
    )
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/reopen")
@roles_required(ROLE_ADMIN)
def reopen_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    reason = request.form.get("reason") or request.form.get("explanation") or ""
    ok, message = reopen_closed_ticket(ticket=ticket, admin=g.current_user, reason=reason)
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/archive")
@roles_required(ROLE_ADMIN)
def archive_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    reason = request.form.get("reason") or request.form.get("explanation") or ""
    ok, message = archive_ticket(ticket=ticket, admin=g.current_user, reason=reason)
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/restore")
@roles_required(ROLE_ADMIN)
def restore_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    reason = request.form.get("reason") or request.form.get("explanation") or ""
    ok, message = restore_ticket(ticket=ticket, admin=g.current_user, reason=reason)
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/status")
@login_required
def update_status_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    ok, message = update_ticket_status(
        ticket=ticket,
        actor=g.current_user,
        raw_target_status=request.form.get("status", ""),
        explanation=request.form.get("explanation", ""),
        resolution=request.form.get("resolution", ""),
    )
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/resolution-decision")
@roles_required(ROLE_USER)
def resolve_decision_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    raw_choice = request.form.get("action") or request.form.get("decision") or ""
    ok, message = process_resolution_decision(
        ticket=ticket,
        requester=g.current_user,
        raw_decision=raw_choice,
        explanation=request.form.get("explanation", ""),
    )
    flash(message, "success" if ok else "error")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


def _attachment_upload_dir() -> Path:
    configured = current_app.config.get("UPLOAD_FOLDER")
    if configured:
        upload_dir = Path(configured)
    else:
        upload_dir = Path(current_app.instance_path) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def _allowed_attachment_filename(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get(
        "ALLOWED_ATTACHMENT_EXTENSIONS",
        {"png", "jpg", "jpeg", "gif", "pdf", "txt", "log", "csv", "zip"},
    )
    return ext in {str(item).lower().lstrip(".") for item in allowed}


@tickets_bp.post("/<int:ticket_id>/attachments")
@login_required
def upload_attachment_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if not _can_comment(g.current_user, ticket):
        flash("You are not authorized to upload attachments to this ticket.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    upload = request.files.get("attachment") or request.files.get("file")
    if not upload or not upload.filename:
        flash("Please choose a file to upload.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    safe_name = secure_filename(upload.filename)
    if not safe_name or not _allowed_attachment_filename(safe_name):
        flash("Unsupported or invalid file type.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    upload_dir = _attachment_upload_dir()
    stored_name = f"{uuid4().hex}_{safe_name}"
    dest_path = upload_dir / stored_name
    upload.save(dest_path)

    file_size = dest_path.stat().st_size

    if file_size == 0:
        dest_path.unlink(missing_ok=True)
        flash("Uploaded file is empty.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    record = Attachment(
        ticket_id=ticket.id,
        uploaded_by=g.current_user.id,
        filename=safe_name,
        storage_path=stored_name,
        content_type=upload.mimetype,
        file_size=file_size,
    )

    try:
        db.session.add(record)
        ticket.updated_at = utc_now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        dest_path.unlink(missing_ok=True)
        raise

    flash(f"Attachment '{safe_name}' uploaded.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.get("/<int:ticket_id>/attachments/<int:attachment_id>/download")
@login_required
def download_attachment_get(ticket_id: int, attachment_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if not can_view_ticket(g.current_user, ticket):
        flash("You are not authorized to view this ticket.", "error")
        return redirect(url_for("tickets.list_tickets"))

    attachment = Attachment.query.filter_by(id=attachment_id, ticket_id=ticket.id).first_or_404()
    upload_dir = _attachment_upload_dir().resolve()
    stored_path = Path(attachment.storage_path)
    target_path = (stored_path if stored_path.is_absolute() else upload_dir / stored_path.name).resolve()
    if not target_path.exists() or not target_path.is_relative_to(upload_dir):
        flash("Attachment file could not be found.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    response = send_from_directory(
        str(target_path.parent),
        target_path.name,
        as_attachment=True,
        download_name=attachment.filename,
        mimetype=attachment.content_type or "application/octet-stream",
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store"
    return response