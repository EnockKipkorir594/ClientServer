from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from app.models import CATEGORIES, PRIORITIES, Ticket, User, db
from app.routes.auth import login_required, roles_required
from app.services.ticket_service import (
    add_comment,
    assign_ticket,
    can_comment_on_ticket,
    can_view_ticket,
    claim_ticket,
    confirm_or_reject_resolution,
    create_ticket,
    list_tickets_for_user,
    update_ticket_status,
)

tickets_bp = Blueprint("tickets", __name__, url_prefix="/tickets")


@tickets_bp.get("")
@login_required
def list_tickets():
    tickets = list_tickets_for_user(
        user=g.current_user,
        status=request.args.get("status"),
        priority=request.args.get("priority"),
        category=request.args.get("category"),
        only_unassigned=request.args.get("unassigned") == "1",
    )
    technicians = (
        User.query.filter_by(role="TECHNICIAN", is_active=True)
        .order_by(User.full_name.asc())
        .all()
        if g.current_user.role == "ADMIN"
        else []
    )
    return render_template(
        "tickets/list.html",
        tickets=tickets,
        categories=CATEGORIES,
        priorities=PRIORITIES,
        technicians=technicians,
        user=g.current_user,
    )


@tickets_bp.get("/new")
@roles_required("USER")
def new_ticket():
    return render_template(
        "tickets/new.html",
        categories=CATEGORIES,
        priorities=PRIORITIES,
    )


@tickets_bp.post("")
@roles_required("USER")
def create_ticket_post():
    ticket, error = create_ticket(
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
        if g.current_user.role == "ADMIN"
        else []
    )
    return render_template(
        "tickets/detail.html",
        ticket=ticket,
        user=g.current_user,
        technicians=technicians,
        can_comment=can_comment_on_ticket(g.current_user, ticket),
    )


@tickets_bp.post("/<int:ticket_id>/claim")
@roles_required("TECHNICIAN")
def claim_ticket_post(ticket_id: int):
    ticket, error, _ = claim_ticket(g.current_user, ticket_id)
    if error:
        flash(error, "error")
        return redirect(url_for("tickets.list_tickets", unassigned="1"))

    flash(f"Ticket {ticket.ticket_reference} claimed.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket.id))


@tickets_bp.post("/<int:ticket_id>/assign")
@roles_required("ADMIN")
def assign_ticket_post(ticket_id: int):
    tech_id_raw = request.form.get("technician_id", "").strip()
    if not tech_id_raw.isdigit():
        flash("Please select a valid technician.", "error")
        return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))

    ticket, error, _ = assign_ticket(
        admin=g.current_user,
        ticket_id=ticket_id,
        technician_id=int(tech_id_raw),
        explanation=request.form.get("explanation", ""),
    )
    if error:
        flash(error, "error")
    else:
        flash(f"Ticket {ticket.ticket_reference} assigned.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))


@tickets_bp.post("/<int:ticket_id>/comments")
@login_required
def add_comment_post(ticket_id: int):
    _, error, _ = add_comment(
        user=g.current_user,
        ticket_id=ticket_id,
        body=request.form.get("comment", ""),
    )
    if error:
        flash(error, "error")
    else:
        flash("Comment added.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))


@tickets_bp.post("/<int:ticket_id>/status")
@roles_required("TECHNICIAN", "ADMIN")
def update_status_post(ticket_id: int):
    ticket, error, _ = update_ticket_status(
        actor=g.current_user,
        ticket_id=ticket_id,
        new_status=request.form.get("status", ""),
        resolution=request.form.get("resolution", ""),
        explanation=request.form.get("explanation", ""),
    )
    if error:
        flash(error, "error")
    else:
        flash(f"Ticket {ticket.ticket_reference} status updated to {ticket.status}.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))


@tickets_bp.post("/<int:ticket_id>/resolve-decision")
@roles_required("USER")
def resolve_decision_post(ticket_id: int):
    ticket, error, _ = confirm_or_reject_resolution(
        requester=g.current_user,
        ticket_id=ticket_id,
        action=request.form.get("action", ""),
        explanation=request.form.get("explanation", ""),
    )
    if error:
        flash(error, "error")
    else:
        flash(f"Ticket {ticket.ticket_reference} is now {ticket.status}.", "success")
    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))
