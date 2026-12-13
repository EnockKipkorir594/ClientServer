from datetime import datetime, timezone
import secrets
from sqlalchemy import update
from app.models import (
    CATEGORIES,
    PRIORITIES,
    Comment,
    Ticket,
    TicketHistory,
    User,
    db,
)


def utc_now():
    return datetime.now(timezone.utc)


def generate_ticket_reference() -> str:
    stamp = utc_now().strftime("%Y%m%d")
    token = secrets.token_hex(3).upper()
    return f"TKT-{stamp}-{token}"


def record_history(
    ticket: Ticket,
    actor: User,
    event_type: str,
    old_value: str | None = None,
    new_value: str | None = None,
    explanation: str | None = None,
):
    entry = TicketHistory(
        ticket=ticket,
        actor=actor,
        event_type=event_type,
        old_value=old_value,
        new_value=new_value,
        explanation=explanation.strip() if explanation else None,
    )
    db.session.add(entry)
    return entry


def can_view_ticket(user: User | None, ticket: Ticket) -> bool:
    if not user or not user.is_active:
        return False
    if user.role == "ADMIN":
        return True
    if user.role == "TECHNICIAN":
        return ticket.assigned_to is None or ticket.assigned_to == user.id
    return ticket.created_by == user.id


def can_comment_on_ticket(user: User | None, ticket: Ticket) -> bool:
    if not user or not user.is_active:
        return False
    if user.role == "ADMIN":
        return True
    if ticket.created_by == user.id:
        return True
    if user.role == "TECHNICIAN" and ticket.assigned_to == user.id:
        return True
    return False


def create_ticket(requester: User, title: str, description: str, category: str, priority: str):
    if not requester or not requester.is_active:
        return None, "Authentication is required to submit a ticket."

    clean_title = (title or "").strip()
    clean_description = (description or "").strip()
    clean_category = (category or "").strip()
    clean_priority = (priority or "").strip().upper()

    if not clean_title or len(clean_title) < 4:
        return None, "Ticket title must be at least 4 characters long."
    if not clean_description or len(clean_description) < 10:
        return None, "Ticket description must be at least 10 characters long."
    if clean_category not in CATEGORIES:
        return None, "Invalid ticket category selected."
    if clean_priority not in PRIORITIES:
        return None, "Invalid ticket priority selected."

    reference = generate_ticket_reference()
    while Ticket.query.filter_by(ticket_reference=reference).first() is not None:
        reference = generate_ticket_reference()

    ticket = Ticket(
        ticket_reference=reference,
        title=clean_title,
        description=clean_description,
        category=clean_category,
        priority=clean_priority,
        status="OPEN",
        created_by=requester.id,
        assigned_to=None,
    )
    db.session.add(ticket)
    db.session.flush()

    record_history(
        ticket=ticket,
        actor=requester,
        event_type="CREATED",
        old_value=None,
        new_value="OPEN",
        explanation=f"Category={clean_category}, Priority={clean_priority}",
    )
    db.session.commit()
    return ticket, None


def list_tickets_for_user(
    user: User,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    only_unassigned: bool = False,
):
    query = Ticket.query

    if user.role == "USER":
        query = query.filter(Ticket.created_by == user.id)
    elif user.role == "TECHNICIAN":
        if only_unassigned:
            query = query.filter(Ticket.assigned_to.is_(None), Ticket.status == "OPEN")
        else:
            query = query.filter(
                (Ticket.assigned_to == user.id)
                | ((Ticket.assigned_to.is_(None)) & (Ticket.status == "OPEN"))
            )
    elif user.role == "ADMIN":
        if only_unassigned:
            query = query.filter(Ticket.assigned_to.is_(None))

    if status:
        clean_status = status.strip().upper()
        if clean_status == "IN PROGRESS":
            clean_status = "IN_PROGRESS"
        query = query.filter(Ticket.status == clean_status)

    if priority:
        query = query.filter(Ticket.priority == priority.strip().upper())

    if category:
        query = query.filter(Ticket.category == category.strip())

    return query.order_by(Ticket.created_at.desc()).all()


def claim_ticket(technician: User, ticket_id: int):
    if not technician or not technician.is_active or technician.role != "TECHNICIAN":
        return None, "Only active technicians can claim tickets.", 403

    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        return None, "Ticket not found.", 404

    if ticket.status not in ("OPEN", "REOPENED"):
        return None, f"Ticket in {ticket.status} status cannot be claimed.", 409

    stmt = (
        update(Ticket)
        .where(
            Ticket.id == ticket_id,
            Ticket.assigned_to.is_(None),
            Ticket.status.in_(("OPEN", "REOPENED")),
        )
        .values(assigned_to=technician.id, updated_at=utc_now())
    )
    result = db.session.execute(stmt)
    if result.rowcount == 0:
        db.session.rollback()
        return None, "Ticket has already been claimed or is no longer available.", 409

    db.session.expire_all()
    claimed_ticket = db.session.get(Ticket, ticket_id)
    record_history(
        ticket=claimed_ticket,
        actor=technician,
        event_type="CLAIMED",
        old_value="UNASSIGNED",
        new_value=f"TECHNICIAN:{technician.id}",
        explanation=f"Claimed by {technician.full_name}",
    )
    db.session.commit()
    return claimed_ticket, None, 200


def assign_ticket(admin: User, ticket_id: int, technician_id: int, explanation: str | None = None):
    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only administrators can assign or reassign tickets.", 403

    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        return None, "Ticket not found.", 404

    tech = db.session.get(User, technician_id)
    if not tech or not tech.is_active or tech.role != "TECHNICIAN":
        return None, "Selected assignee must be an active technician.", 400

    prev_tech = f"TECHNICIAN:{ticket.assigned_to}" if ticket.assigned_to else "UNASSIGNED"
    event_type = "REASSIGNED" if ticket.assigned_to else "ASSIGNED"

    ticket.assigned_to = tech.id
    ticket.updated_at = utc_now()
    record_history(
        ticket=ticket,
        actor=admin,
        event_type=event_type,
        old_value=prev_tech,
        new_value=f"TECHNICIAN:{tech.id}",
        explanation=explanation or f"Assigned to {tech.full_name}",
    )
    db.session.commit()
    return ticket, None, 200


def add_comment(user: User, ticket_id: int, body: str):
    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        return None, "Ticket not found.", 404

    if not can_comment_on_ticket(user, ticket):
        return None, "You are not authorized to comment on this ticket.", 403

    clean_body = (body or "").strip()
    if not clean_body:
        return None, "Comment cannot be empty.", 400

    comment = Comment(ticket_id=ticket.id, user_id=user.id, comment=clean_body)
    ticket.updated_at = utc_now()
    db.session.add(comment)
    db.session.commit()
    return comment, None, 201


def update_ticket_status(
    actor: User,
    ticket_id: int,
    new_status: str,
    resolution: str | None = None,
    explanation: str | None = None,
):
    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        return None, "Ticket not found.", 404

    target = (new_status or "").strip().upper().replace(" ", "_")
    old_status = ticket.status

    if target == "CLOSED" and actor.role == "ADMIN":
        clean_explanation = (explanation or "").strip()
        if not clean_explanation:
            return None, "An explanation is required for an administrative closure override.", 400
        ticket.status = "CLOSED"
        ticket.closed_at = utc_now()
        ticket.updated_at = utc_now()
        record_history(
            ticket=ticket,
            actor=actor,
            event_type="ADMIN_OVERRIDE_CLOSE",
            old_value=old_status,
            new_value="CLOSED",
            explanation=clean_explanation,
        )
        db.session.commit()
        return ticket, None, 200

    if actor.role != "TECHNICIAN" or ticket.assigned_to != actor.id:
        return None, "Only the assigned technician can update ticket work status.", 403

    if target == "IN_PROGRESS":
        if old_status not in ("OPEN", "REOPENED"):
            return None, f"Cannot move ticket from {old_status} to IN_PROGRESS.", 409
        ticket.status = "IN_PROGRESS"
        ticket.updated_at = utc_now()
        record_history(
            ticket=ticket,
            actor=actor,
            event_type="STATUS_CHANGE",
            old_value=old_status,
            new_value="IN_PROGRESS",
            explanation=explanation,
        )
    elif target == "RESOLVED":
        if old_status not in ("OPEN", "IN_PROGRESS", "REOPENED"):
            return None, f"Cannot resolve ticket from {old_status}.", 409
        clean_resolution = (resolution or "").strip()
        if not clean_resolution:
            return None, "Resolution details are required before marking a ticket RESOLVED.", 400
        ticket.resolution = clean_resolution
        ticket.status = "RESOLVED"
        ticket.resolved_at = utc_now()
        ticket.updated_at = utc_now()
        record_history(
            ticket=ticket,
            actor=actor,
            event_type="RESOLVED",
            old_value=old_status,
            new_value="RESOLVED",
            explanation=clean_resolution,
        )
    else:
        return None, f"Invalid or disallowed status transition to {target}.", 400

    db.session.commit()
    return ticket, None, 200


def confirm_or_reject_resolution(requester: User, ticket_id: int, action: str, explanation: str | None = None):
    ticket = db.session.get(Ticket, ticket_id)
    if not ticket:
        return None, "Ticket not found.", 404

    if ticket.created_by != requester.id:
        return None, "Only the ticket owner can confirm or reject a resolution.", 403

    if ticket.status != "RESOLVED":
        return None, "Ticket must be in RESOLVED status for confirmation or rejection.", 409

    clean_action = (action or "").strip().lower()
    clean_explanation = (explanation or "").strip()

    if clean_action == "confirm":
        ticket.status = "CLOSED"
        ticket.closed_at = utc_now()
        ticket.updated_at = utc_now()
        record_history(
            ticket=ticket,
            actor=requester,
            event_type="RESOLUTION_CONFIRMED",
            old_value="RESOLVED",
            new_value="CLOSED",
            explanation=clean_explanation or "Resolution confirmed by requester.",
        )
        db.session.commit()
        return ticket, None, 200

    if clean_action == "reject":
        if not clean_explanation:
            return None, "Please provide an explanation when rejecting a resolution.", 400
        ticket.status = "OPEN"
        ticket.assigned_to = None
        ticket.updated_at = utc_now()
        record_history(
            ticket=ticket,
            actor=requester,
            event_type="RESOLUTION_REJECTED",
            old_value="RESOLVED",
            new_value="OPEN",
            explanation=clean_explanation,
        )
        db.session.commit()
        return ticket, None, 200

    return None, "Invalid resolution action.", 400
