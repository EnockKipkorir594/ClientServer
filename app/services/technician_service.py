from sqlalchemy import case, func, select

from app.extensions import db
from app.models import (
    AssignmentHistory,
    Ticket,
    TicketAccessRevocation,
    User,
)
from app.services.audit_service import record_audit_event


def list_technician_workloads(admin):
    """Return live workload metrics for active technicians."""

    if (
        admin is None
        or not admin.is_active
        or admin.role != "ADMIN"
    ):
        return None, "Only active administrators can view technician workloads."

    active_count = func.coalesce(
        func.sum(
            case(
                (Ticket.status == "IN_PROGRESS", 1),
                else_=0,
            )
        ),
        0,
    ).label("active_workload")

    awaiting_count = func.coalesce(
        func.sum(
            case(
                (Ticket.status == "RESOLVED", 1),
                else_=0,
            )
        ),
        0,
    ).label("awaiting_confirmation")

    statement = (
        select(User, active_count, awaiting_count)
        .outerjoin(
            Ticket,
            (Ticket.assigned_to == User.id)
            & (Ticket.is_archived.is_(False)),
        )
        .where(
            User.role == "TECHNICIAN",
            User.is_active.is_(True),
        )
        .group_by(User.id)
        .order_by(User.full_name.asc(), User.id.asc())
    )

    rows = db.session.execute(statement).all()

    workloads = [
        {
            "technician": technician,
            "active_workload": int(active or 0),
            "awaiting_confirmation": int(awaiting or 0),
            "total_assigned": int(active or 0) + int(awaiting or 0),
        }
        for technician, active, awaiting in rows
    ]

    return workloads, None


def list_retained_technicians_for_ticket(admin, ticket_id):
    """List technicians with assignment history for a ticket."""

    if (
        admin is None
        or not admin.is_active
        or admin.role != "ADMIN"
    ):
        return None, "Only active administrators can view retained technicians."

    ticket = db.session.get(Ticket, ticket_id)

    if ticket is None:
        return None, "Ticket not found."

    history_rows = (
        db.session.query(AssignmentHistory.from_technician_id)
        .filter(
            AssignmentHistory.ticket_id == ticket_id,
            AssignmentHistory.from_technician_id.isnot(None),
        )
        .distinct()
        .all()
    )

    technician_ids = [row[0] for row in history_rows]

    if not technician_ids:
        return [], None

    technicians = (
        User.query
        .filter(User.id.in_(technician_ids))
        .order_by(User.full_name.asc())
        .all()
    )

    revocations = (
        TicketAccessRevocation.query
        .filter(
            TicketAccessRevocation.ticket_id == ticket_id,
            TicketAccessRevocation.user_id.in_(technician_ids),
        )
        .all()
    )

    revocations_by_user = {
        revocation.user_id: revocation
        for revocation in revocations
    }

    results = []

    for technician in technicians:
        revocation = revocations_by_user.get(technician.id)

        results.append({
            "technician": technician,
            "is_current_assignee": (
                ticket.assigned_to == technician.id
            ),
            "is_revoked": revocation is not None,
            "revocation": revocation,
        })

    return results, None


def revoke_retained_technician_access(
    admin,
    ticket_id,
    technician_id,
    reason,
):
    """Revoke a former technician's retained access to a ticket."""

    if (
        admin is None
        or not admin.is_active
        or admin.role != "ADMIN"
    ):
        return None, "Only active administrators can revoke technician access."

    clean_reason = (reason or "").strip()

    if not clean_reason:
        return None, "A revocation reason is required."

    if len(clean_reason) > 500:
        return None, "The revocation reason cannot exceed 500 characters."

    ticket = db.session.get(Ticket, ticket_id)

    if ticket is None:
        return None, "Ticket not found."

    technician = db.session.get(User, technician_id)

    if technician is None or technician.role != "TECHNICIAN":
        return None, "The selected user is not a technician."

    if ticket.assigned_to == technician.id:
        return None, "You cannot revoke access from the current assignee."

    previous_assignment = (
        AssignmentHistory.query
        .filter_by(
            ticket_id=ticket.id,
            from_technician_id=technician.id,
        )
        .first()
    )

    if previous_assignment is None:
        return None, "The technician has no previous assignment on this ticket."

    existing_revocation = (
        TicketAccessRevocation.query
        .filter_by(
            ticket_id=ticket.id,
            user_id=technician.id,
        )
        .first()
    )

    if existing_revocation is not None:
        return None, "Access has already been revoked for this technician."

    revocation = TicketAccessRevocation(
        ticket_id=ticket.id,
        user_id=technician.id,
        revoked_by=admin.id,
        reason=clean_reason,
    )

    try:
        db.session.add(revocation)

        record_audit_event(
            action="TECHNICIAN_ACCESS_REVOKED",
            actor=admin,
            target_type="Ticket",
            target_id=ticket.id,
            old_values={
                "technician_id": technician.id,
                "retained_access": True,
            },
            new_values={
                "technician_id": technician.id,
                "retained_access": False,
            },
            reason=clean_reason,
        )

        db.session.commit()

        return revocation, None

    except Exception:
        db.session.rollback()
        raise
