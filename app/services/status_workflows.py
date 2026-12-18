from datetime import datetime, timezone

from app.extensions import db
from app.models import (
    AssignmentHistory,
    Resolution,
    ResolutionResponse,
    StatusHistory,
    Ticket,
    TicketHistory,
    User,
)
from app.notifications.services import create_notification
from app.services.audit_service import record_audit_event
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


def _record_status_history(
    ticket: Ticket,
    actor: User,
    from_status: str | None,
    to_status: str,
    reason: str | None = None,
) -> StatusHistory:
    entry = StatusHistory(
        ticket_id=ticket.id,
        changed_by=actor.id,
        from_status=from_status,
        to_status=to_status,
        reason=reason,
    )
    db.session.add(entry)
    return entry


def _notify(
    user_id: int | None,
    ticket_id: int | None,
    message: str,
    notification_type: str = "GENERAL",
) -> None:
    create_notification(
        user_id=user_id,
        ticket_id=ticket_id,
        message=message,
        notification_type=notification_type,
    )


def claim_ticket(ticket: Ticket, technician: User) -> tuple[bool, str]:
    if technician.role != ROLE_TECHNICIAN or not technician.is_active:
        return False, "Only active technicians can claim tickets."

    updated = (
        Ticket.query.filter(
            Ticket.id == ticket.id,
            Ticket.assigned_to.is_(None),
            Ticket.status == "OPEN",
            Ticket.is_archived.is_(False),
        )
        .update(
            {
                Ticket.assigned_to: technician.id,
                Ticket.status: "IN_PROGRESS",
                Ticket.updated_at: _now_utc(),
            },
            synchronize_session=False,
        )
    )
    if updated != 1:
        db.session.rollback()
        return False, "Ticket is already claimed or cannot be claimed in its current state."

    db.session.refresh(ticket)
    db.session.add(
        AssignmentHistory(
            ticket_id=ticket.id,
            changed_by=technician.id,
            from_technician_id=None,
            to_technician_id=technician.id,
            action_type="CLAIMED",
            reason=f"Claimed by {technician.full_name}",
        )
    )
    _record_status_history(
        ticket=ticket,
        actor=technician,
        from_status="OPEN",
        to_status="IN_PROGRESS",
        reason=f"Claimed by {technician.full_name}",
    )
    _record_history(
        ticket=ticket,
        actor=technician,
        event_type="CLAIMED",
        old_value="UNASSIGNED",
        new_value=f"TECHNICIAN:{technician.id}",
        explanation=f"Claimed by {technician.full_name}",
    )
    _record_history(
        ticket=ticket,
        actor=technician,
        event_type="STATUS_CHANGE",
        old_value="OPEN",
        new_value="IN_PROGRESS",
        explanation=f"Claimed by {technician.full_name}",
    )
    record_audit_event(
        action="TICKET_CLAIMED",
        actor=technician,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={
            "assigned_to": None,
            "status": "OPEN",
        },
        new_values={
            "assigned_to": technician.id,
            "status": "IN_PROGRESS",
        },
        reason=f"Claimed by {technician.full_name}",
        details=(
            f"Assigned to technician {technician.id}; "
            "status OPEN -> IN_PROGRESS"
        ),
    )
    _notify(
        ticket.created_by,
        ticket.id,
        f"Ticket {ticket.ticket_reference} was claimed by {technician.full_name}.",
        notification_type="TICKET_CLAIMED",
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
    if ticket.is_archived:
        return False, "Archived tickets cannot be assigned."

    tech = db.session.get(User, technician_id) if technician_id else None
    if not tech or tech.role != ROLE_TECHNICIAN or not tech.is_active:
        return False, "Select a valid active technician."

    if getattr(ticket, "is_archived", False):
        return False, "Cannot assign or reassign an archived ticket."
    if ticket.status in ("RESOLVED", "CLOSED"):
        return False, f"Cannot assign or reassign a ticket in {ticket.status} status."

    cleaned_reason = (explanation or "").strip()
    prev_tech_id = ticket.assigned_to
    is_reassignment = prev_tech_id is not None and prev_tech_id != tech.id

    if is_reassignment and not cleaned_reason:
        return False, "A reason is required when reassigning a ticket."

    prev_val = f"TECHNICIAN:{prev_tech_id}" if prev_tech_id else "UNASSIGNED"
    old_status = ticket.status

    ticket.assigned_to = tech.id
    if ticket.status == "OPEN":
        ticket.status = "IN_PROGRESS"

    db.session.add(
        AssignmentHistory(
            ticket_id=ticket.id,
            changed_by=admin.id,
            from_technician_id=prev_tech_id,
            to_technician_id=tech.id,
            action_type="REASSIGNED" if is_reassignment else "ASSIGNED",
            reason=cleaned_reason or f"Assigned to {tech.full_name}",
        )
    )
    _record_history(
        ticket=ticket,
        actor=admin,
        event_type="ASSIGNED",
        old_value=prev_val,
        new_value=f"TECHNICIAN:{tech.id}",
        explanation=cleaned_reason or f"Assigned to {tech.full_name}",
    )
    if ticket.status != old_status:
        _record_status_history(
            ticket=ticket,
            actor=admin,
            from_status=old_status,
            to_status=ticket.status,
            reason=cleaned_reason or "Started automatically upon assignment",
        )
        _record_history(
            ticket=ticket,
            actor=admin,
            event_type="STATUS_CHANGE",
            old_value=old_status,
            new_value=ticket.status,
            explanation="Started automatically upon assignment",
        )
    record_audit_event(
        action="TICKET_ASSIGNED",
        actor=admin,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={"assigned_to": prev_tech_id, "status": old_status},
        new_values={"assigned_to": tech.id, "status": ticket.status},
        reason=cleaned_reason or f"Assigned to {tech.full_name}",
        details=f"From={prev_val} To=TECHNICIAN:{tech.id} Status={ticket.status}",
    )
    _notify(
        tech.id,
        ticket.id,
        f"Ticket {ticket.ticket_reference} was assigned to you.",
        notification_type="TICKET_ASSIGNED",
    )
    _notify(
        ticket.created_by,
        ticket.id,
        f"Ticket {ticket.ticket_reference} was assigned to {tech.full_name}.",
        notification_type="TICKET_ASSIGNED",
    )
    db.session.commit()
    return True, "Ticket assignment updated."


def reopen_closed_ticket(
    ticket: Ticket,
    admin: User,
    reason: str = "",
) -> tuple[bool, str]:
    if admin.role != ROLE_ADMIN or not admin.is_active:
        return False, "Only active administrators can reopen closed tickets."
    if ticket.status != "CLOSED":
        return False, "Only CLOSED tickets can be reopened by an administrator."
    if ticket.is_archived:
        return False, "Restore the ticket from archive before reopening."

    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        return False, "A reason is required to reopen a closed ticket."

    prev_tech_id = ticket.assigned_to
    ticket.status = "OPEN"
    ticket.closed_at = None
    ticket.assigned_to = None

    if prev_tech_id is not None:
        db.session.add(
            AssignmentHistory(
                ticket_id=ticket.id,
                changed_by=admin.id,
                from_technician_id=prev_tech_id,
                to_technician_id=None,
                action_type="UNASSIGNED_ON_REOPEN",
                reason=cleaned_reason,
            )
        )
        _record_history(
            ticket=ticket,
            actor=admin,
            event_type="ASSIGNED",
            old_value=f"TECHNICIAN:{prev_tech_id}",
            new_value="UNASSIGNED",
            explanation=cleaned_reason,
        )

    _record_status_history(
        ticket=ticket,
        actor=admin,
        from_status="CLOSED",
        to_status="OPEN",
        reason=cleaned_reason,
    )
    _record_history(
        ticket=ticket,
        actor=admin,
        event_type="REOPENED",
        old_value="CLOSED",
        new_value="OPEN",
        explanation=cleaned_reason,
    )
    record_audit_event(
        action="TICKET_REOPENED",
        actor=admin,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={"status": "CLOSED", "assigned_to": prev_tech_id},
        new_values={"status": "OPEN", "assigned_to": None},
        reason=cleaned_reason,
        details=cleaned_reason,
    )
    _notify(
        ticket.created_by,
        ticket.id,
        f"Ticket {ticket.ticket_reference} was reopened by an administrator.",
        notification_type="TICKET_REOPENED",
    )
    if prev_tech_id:
        _notify(
            prev_tech_id,
            ticket.id,
            f"Ticket {ticket.ticket_reference} was reopened and unassigned.",
            notification_type="TICKET_REOPENED",
        )
    db.session.commit()
    return True, "Closed ticket reopened to OPEN."


def archive_ticket(
    ticket: Ticket,
    admin: User,
    reason: str = "",
) -> tuple[bool, str]:
    if admin.role != ROLE_ADMIN or not admin.is_active:
        return False, "Only active administrators can archive tickets."
    if ticket.status != "CLOSED":
        return False, "Only CLOSED tickets can be archived."
    if ticket.is_archived:
        return False, "Ticket is already archived."

    cleaned_reason = (reason or "").strip() or "Archived by administrator"
    ticket.is_archived = True
    ticket.archived_at = _now_utc()
    ticket.archived_by = admin.id
    ticket.archive_reason = cleaned_reason

    _record_history(
        ticket=ticket,
        actor=admin,
        event_type="ARCHIVED",
        old_value="ACTIVE",
        new_value="ARCHIVED",
        explanation=cleaned_reason,
    )
    record_audit_event(
        action="TICKET_ARCHIVED",
        actor=admin,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={"is_archived": False},
        new_values={"is_archived": True},
        reason=cleaned_reason,
        details=cleaned_reason,
    )
    db.session.commit()
    return True, "Ticket archived."


def restore_ticket(
    ticket: Ticket,
    admin: User,
    reason: str = "",
) -> tuple[bool, str]:
    if admin.role != ROLE_ADMIN or not admin.is_active:
        return False, "Only active administrators can restore archived tickets."
    if not ticket.is_archived:
        return False, "Ticket is not archived."

    cleaned_reason = (reason or "").strip() or "Restored from archive by administrator"
    ticket.is_archived = False
    ticket.archived_at = None
    ticket.archived_by = None
    ticket.archive_reason = None

    _record_history(
        ticket=ticket,
        actor=admin,
        event_type="RESTORED",
        old_value="ARCHIVED",
        new_value="ACTIVE",
        explanation=cleaned_reason,
    )
    record_audit_event(
        action="TICKET_RESTORED",
        actor=admin,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={"is_archived": True},
        new_values={"is_archived": False},
        reason=cleaned_reason,
        details=cleaned_reason,
    )
    db.session.commit()
    return True, "Ticket restored from archive."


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

    if ticket.is_archived:
        return False, "Archived tickets cannot change status."

    if actor.role != ROLE_TECHNICIAN or not actor.is_active or ticket.assigned_to != actor.id:
        return False, "Only the assigned technician can update work status."

    if target == "IN_PROGRESS":
        if old_status not in ("OPEN", "IN_PROGRESS"):
            return False, f"Cannot move ticket from {old_status} to IN_PROGRESS."
        ticket.status = "IN_PROGRESS"
        event_type = "STATUS_CHANGE"
        detail = cleaned_explanation or None
    elif target == "RESOLVED":
        if old_status not in ("OPEN", "IN_PROGRESS"):
            return False, f"Cannot resolve ticket from {old_status}."
        if not cleaned_resolution:
            return False, "Resolution details are required before marking RESOLVED."
        ticket.resolution = cleaned_resolution
        ticket.status = "RESOLVED"
        ticket.resolved_at = _now_utc()
        event_type = "STATUS_CHANGE"
        detail = cleaned_resolution
        db.session.add(
            Resolution(
                ticket_id=ticket.id,
                submitted_by=actor.id,
                summary=cleaned_resolution,
            )
        )
    else:
        return False, "Unsupported status transition."

    _record_status_history(
        ticket=ticket,
        actor=actor,
        from_status=old_status,
        to_status=ticket.status,
        reason=detail,
    )
    _record_history(
        ticket=ticket,
        actor=actor,
        event_type=event_type,
        old_value=old_status,
        new_value=ticket.status,
        explanation=detail,
    )
    record_audit_event(
        action="TICKET_STATUS_UPDATED",
        actor=actor,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={"status": old_status},
        new_values={"status": ticket.status},
        reason=detail,
        details=f"{old_status} -> {ticket.status}",
    )
    _notify(
        ticket.created_by,
        ticket.id,
        f"Ticket {ticket.ticket_reference} moved to {ticket.status}.",
        notification_type="TICKET_STATUS_UPDATED",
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
    if ticket.created_by != requester.id or ticket.status != "RESOLVED" or ticket.is_archived:
        return False, "Resolution decision is not permitted on this ticket."

    latest_res = (
        Resolution.query.filter_by(ticket_id=ticket.id)
        .order_by(Resolution.id.desc())
        .first()
    )
    if latest_res is not None and latest_res.response is not None:
        return False, "This resolution has already received a response."

    decision = (raw_decision or "").strip().lower()
    cleaned_explanation = (explanation or "").strip()
    prev_tech_id = ticket.assigned_to

    if decision == "confirm":
        ticket.status = "CLOSED"
        ticket.closed_at = _now_utc()
        event_type = "RESOLUTION_CONFIRMED"
        new_val = "CLOSED"
        _record_status_history(
            ticket=ticket,
            actor=requester,
            from_status="RESOLVED",
            to_status="CLOSED",
            reason=cleaned_explanation or "Resolution confirmed by requester",
        )
        _record_history(
            ticket=ticket,
            actor=requester,
            event_type=event_type,
            old_value="RESOLVED",
            new_value=new_val,
            explanation=cleaned_explanation or None,
        )
    elif decision == "reject":
        if not cleaned_explanation:
            return False, "Please explain why you are rejecting the resolution."
        ticket.status = "OPEN"
        ticket.assigned_to = None
        ticket.closed_at = None
        event_type = "RESOLUTION_REJECTED"
        new_val = "OPEN"

        if prev_tech_id is not None:
            db.session.add(
                AssignmentHistory(
                    ticket_id=ticket.id,
                    changed_by=requester.id,
                    from_technician_id=prev_tech_id,
                    to_technician_id=None,
                    action_type="UNASSIGNED_ON_REJECTION",
                    reason=cleaned_explanation,
                )
            )
            _record_history(
                ticket=ticket,
                actor=requester,
                event_type="ASSIGNED",
                old_value=f"TECHNICIAN:{prev_tech_id}",
                new_value="UNASSIGNED",
                explanation=cleaned_explanation,
            )

        _record_status_history(
            ticket=ticket,
            actor=requester,
            from_status="RESOLVED",
            to_status="OPEN",
            reason=cleaned_explanation,
        )
        _record_history(
            ticket=ticket,
            actor=requester,
            event_type=event_type,
            old_value="RESOLVED",
            new_value=new_val,
            explanation=cleaned_explanation,
        )
    else:
        return False, "Invalid decision selected."

    if latest_res is not None:
        db.session.add(
            ResolutionResponse(
                resolution_id=latest_res.id,
                ticket_id=ticket.id,
                responded_by=requester.id,
                decision=decision.upper(),
                explanation=cleaned_explanation or None,
            )
        )

    record_audit_event(
        action="RESOLUTION_DECISION",
        actor=requester,
        target_type="Ticket",
        target_id=ticket.id,
        old_values={
            "status": "RESOLVED",
            "assigned_to": prev_tech_id,
        },
        new_values={
            "status": ticket.status,
            "assigned_to": ticket.assigned_to,
            "decision": decision.upper(),
        },
        reason=cleaned_explanation or (
            "Resolution confirmed by requester"
            if decision == "confirm"
            else None
        ),
        details=f"Decision={decision.upper()} -> {ticket.status}",
    )
    _notify(
        prev_tech_id,
        ticket.id,
        f"Requester {decision.upper()}ed resolution for {ticket.ticket_reference}.",
        notification_type="RESOLUTION_DECISION",
    )
    db.session.commit()
    return True, "Resolution decision recorded."
