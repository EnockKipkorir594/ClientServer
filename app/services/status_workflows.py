from datetime import datetime, timezone

from app.extensions import db
from app.models import Ticket, TicketHistory, User
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _record_history(
    ticket: Ticket,
    actor: User,
    event_type: str,
    old_value: str | None,
    new_value: str | None,
    explanation: str | None = None,
) -> TicketHistory:
    entry = TicketHistory(
        ticket_id=ticket.id,
        changed_by=actor.id,
        event_type=event_type,
        old_value=old_value,
        new_value=new_value,
        explanation=explanation,
    )
    db.session.add(entry)
    return entry


def claim_ticket(ticket: Ticket, technician: User) -> tuple[bool, str]:
    if technician.role != ROLE_TECHNICIAN or not technician.is_active:
        return False, "Only active technicians can claim tickets."
    if ticket.assigned_to is not None:
        return False, "Ticket is already assigned."
    if ticket.status not in ("OPEN", "REOPENED"):
        return False, "Ticket cannot be claimed in its current state."

    ticket.assigned_to = technician.id
    _record_history(
        ticket=ticket,
        actor=technician,
        event_type="CLAIMED",
        old_value="UNASSIGNED",
        new_value=f"TECHNICIAN:{technician.id}",
        explanation=f"Claimed by {technician.full_name}",
    )
    db.session.commit()
    return True, "Ticket claimed."


def assign_ticket(
    ticket: Ticket,
    admin: User,
    technician_id: int | None,
    explanation: str = "",
) -> tuple[bool, str]:
    if admin.role != ROLE_ADMIN or not admin.is_active:
        return False, "Only active administrators can assign tickets."

    tech = db.session.get(User, technician_id) if technician_id else None
    if not tech or tech.role != ROLE_TECHNICIAN or not tech.is_active:
        return False, "Select a valid active technician."

    prev_val = f"TECHNICIAN:{ticket.assigned_to}" if ticket.assigned_to else "UNASSIGNED"
    ticket.assigned_to = tech.id
    note = (explanation or "").strip() or f"Assigned to {tech.full_name}"
    _record_history(
        ticket=ticket,
        actor=admin,
        event_type="ASSIGNED",
        old_value=prev_val,
        new_value=f"TECHNICIAN:{tech.id}",
        explanation=note,
    )
    db.session.commit()
    return True, "Ticket assignment updated."


def update_ticket_status(
    ticket: Ticket,
    actor: User,
    raw_target_status: str,
    explanation: str = "",
    resolution: str = "",
) -> tuple[bool, str]:
    target = (raw_target_status or "").strip().upper().replace(" ", "_")
    cleaned_explanation = (explanation or "").strip()
    cleaned_resolution = (resolution or "").strip()
    old_status = ticket.status

    if target == "CLOSED" and actor.role == ROLE_ADMIN and actor.is_active:
        if not cleaned_explanation:
            return False, "Explanation is required for administrative closure."
        ticket.status = "CLOSED"
        ticket.closed_at = _now_utc()
        _record_history(
            ticket=ticket,
            actor=actor,
            event_type="ADMIN_OVERRIDE_CLOSE",
            old_value=old_status,
            new_value="CLOSED",
            explanation=cleaned_explanation,
        )
        db.session.commit()
        return True, "Ticket closed."

    if actor.role != ROLE_TECHNICIAN or not actor.is_active or ticket.assigned_to != actor.id:
        return False, "Only the assigned technician can update work status."

    if target == "IN_PROGRESS":
        if old_status not in ("OPEN", "REOPENED", "IN_PROGRESS"):
            return False, f"Cannot move ticket from {old_status} to IN_PROGRESS."
        ticket.status = "IN_PROGRESS"
        event_type = "STATUS_CHANGE"
        detail = cleaned_explanation or None
    elif target == "RESOLVED":
        if old_status not in ("OPEN", "IN_PROGRESS", "REOPENED"):
            return False, f"Cannot resolve ticket from {old_status}."
        if not cleaned_resolution:
            return False, "Resolution details are required before marking RESOLVED."
        ticket.resolution = cleaned_resolution
        ticket.status = "RESOLVED"
        ticket.resolved_at = _now_utc()
        event_type = "STATUS_CHANGE"
        detail = cleaned_resolution
    else:
        return False, "Unsupported status transition."

    _record_history(
        ticket=ticket,
        actor=actor,
        event_type=event_type,
        old_value=old_status,
        new_value=ticket.status,
        explanation=detail,
    )
    db.session.commit()
    return True, "Ticket status updated."


def process_resolution_decision(
    ticket: Ticket,
    requester: User,
    raw_decision: str,
    explanation: str = "",
) -> tuple[bool, str]:
    if requester.role != ROLE_USER or not requester.is_active:
        return False, "Only active requesters can submit resolution decisions."
    if ticket.created_by != requester.id or ticket.status != "RESOLVED":
        return False, "Resolution decision is not permitted on this ticket."

    decision = (raw_decision or "").strip().lower()
    cleaned_explanation = (explanation or "").strip()

    if decision == "confirm":
        ticket.status = "CLOSED"
        ticket.closed_at = _now_utc()
        event_type = "RESOLUTION_CONFIRMED"
        new_val = "CLOSED"
    elif decision == "reject":
        if not cleaned_explanation:
            return False, "Please explain why you are rejecting the resolution."
        ticket.status = "REOPENED"
        ticket.closed_at = None
        event_type = "RESOLUTION_REJECTED"
        new_val = "REOPENED"
    else:
        return False, "Invalid decision selected."

    _record_history(
        ticket=ticket,
        actor=requester,
        event_type=event_type,
        old_value="RESOLVED",
        new_value=new_val,
        explanation=cleaned_explanation or None,
    )
    db.session.commit()
    return True, "Resolution decision recorded."
