from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.extensions import db
from app.models import Comment, Ticket, TicketHistory, User
from app.services.permissions import (
    ROLE_ADMIN,
    ROLE_TECHNICIAN,
    ROLE_USER,
    can_view_ticket,
    login_required,
    roles_required,
)
from app.tickets.forms import CATEGORIES, PRIORITIES, STATUSES
from app.tickets.services import create_ticket_submission, list_tickets_for_actor

tickets_bp = Blueprint("tickets", __name__, url_prefix="/tickets")


def _can_comment(user: User, ticket: Ticket) -> bool:
    if not user or not getattr(user, "is_active", False):
        return False
    if ticket.status == "CLOSED":
        return False
    return can_view_ticket(user, ticket)


@tickets_bp.get("")
@login_required
def list_tickets():
    tickets = list_tickets_for_actor(
        actor=g.current_user,
        status=request.args.get("status"),
        priority=request.args.get("priority"),
        category=request.args.get("category"),
        query_text=request.args.get("q"),
        only_unassigned=request.args.get("unassigned") == "1",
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
        categories=CATEGORIES,
        priorities=PRIORITIES,
        statuses=STATUSES,
        technicians=technicians,
        user=g.current_user,
    )


@tickets_bp.get("/new")
@roles_required(ROLE_USER)
def new_ticket():
    return render_template(
        "tickets/new.html",
        categories=CATEGORIES,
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
        priority=request.form.get("priority", ""),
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
    return render_template(
        "tickets/detail.html",
        ticket=ticket,
        user=g.current_user,
        technicians=technicians,
        can_comment=_can_comment(g.current_user, ticket),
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

    comment = Comment(ticket_id=ticket.id, user_id=g.current_user.id, comment=body)
    db.session.add(comment)
    db.session.commit()
    flash("Comment added.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/claim")
@roles_required(ROLE_TECHNICIAN)
def claim_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if ticket.assigned_to is not None or ticket.status not in ("OPEN", "REOPENED"):
        flash("Ticket cannot be claimed in its current state.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    ticket.assigned_to = g.current_user.id
    db.session.add(
        TicketHistory(
            ticket_id=ticket.id,
            changed_by=g.current_user.id,
            event_type="CLAIMED",
            old_value="UNASSIGNED",
            new_value=f"TECHNICIAN:{g.current_user.id}",
            explanation=f"Claimed by {g.current_user.full_name}",
        )
    )
    db.session.commit()
    flash("Ticket claimed.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/assign")
@roles_required(ROLE_ADMIN)
def assign_ticket_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    tech_id = request.form.get("technician_id", type=int)
    tech = db.session.get(User, tech_id) if tech_id else None
    if not tech or tech.role != ROLE_TECHNICIAN or not tech.is_active:
        flash("Select a valid active technician.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    prev_val = f"TECHNICIAN:{ticket.assigned_to}" if ticket.assigned_to else "UNASSIGNED"
    ticket.assigned_to = tech.id
    db.session.add(
        TicketHistory(
            ticket_id=ticket.id,
            changed_by=g.current_user.id,
            event_type="ASSIGNED",
            old_value=prev_val,
            new_value=f"TECHNICIAN:{tech.id}",
            explanation=(request.form.get("explanation") or "").strip() or f"Assigned to {tech.full_name}",
        )
    )
    db.session.commit()
    flash("Ticket assignment updated.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/status")
@login_required
def update_status_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    target = (request.form.get("status") or "").strip().upper().replace(" ", "_")
    explanation = (request.form.get("explanation") or "").strip()
    resolution = (request.form.get("resolution") or "").strip()

    if target == "CLOSED" and g.current_user.role == ROLE_ADMIN:
        if not explanation:
            flash("Explanation is required for administrative closure.", "error")
            return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))
        old_status = ticket.status
        ticket.status = "CLOSED"
        db.session.add(
            TicketHistory(
                ticket_id=ticket.id,
                changed_by=g.current_user.id,
                event_type="ADMIN_OVERRIDE_CLOSE",
                old_value=old_status,
                new_value="CLOSED",
                explanation=explanation,
            )
        )
        db.session.commit()
        flash("Ticket closed.", "success")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    if g.current_user.role != ROLE_TECHNICIAN or ticket.assigned_to != g.current_user.id:
        flash("Only the assigned technician can update work status.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    old_status = ticket.status
    if target == "IN_PROGRESS":
        ticket.status = "IN_PROGRESS"
    elif target == "RESOLVED":
        if not resolution:
            flash("Resolution details are required before marking RESOLVED.", "error")
            return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))
        ticket.resolution = resolution
        ticket.status = "RESOLVED"
    else:
        flash("Unsupported status transition.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    db.session.add(
        TicketHistory(
            ticket_id=ticket.id,
            changed_by=g.current_user.id,
            event_type="STATUS_CHANGE",
            old_value=old_status,
            new_value=ticket.status,
            explanation=resolution or explanation or None,
        )
    )
    db.session.commit()
    flash("Ticket status updated.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/resolution-decision")
@roles_required(ROLE_USER)
def resolve_decision_post(ticket_id: int):
    ticket = db.get_or_404(Ticket, ticket_id)
    if ticket.created_by != g.current_user.id or ticket.status != "RESOLVED":
        flash("Resolution decision is not permitted on this ticket.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    decision = (request.form.get("decision") or "").strip().lower()
    explanation = (request.form.get("explanation") or "").strip()

    if decision == "confirm":
        ticket.status = "CLOSED"
        event_type = "RESOLUTION_CONFIRMED"
        new_val = "CLOSED"
    elif decision == "reject":
        if not explanation:
            flash("Please explain why you are rejecting the resolution.", "error")
            return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))
        ticket.status = "REOPENED"
        event_type = "RESOLUTION_REJECTED"
        new_val = "REOPENED"
    else:
        flash("Invalid decision selected.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))

    db.session.add(
        TicketHistory(
            ticket_id=ticket.id,
            changed_by=g.current_user.id,
            event_type=event_type,
            old_value="RESOLVED",
            new_value=new_val,
            explanation=explanation or None,
        )
    )
    db.session.commit()
    flash("Resolution decision recorded.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))
