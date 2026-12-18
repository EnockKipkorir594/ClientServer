from datetime import datetime, timezone
import secrets

from app.extensions import db
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER, is_requester
from app.services.audit_service import record_audit_event
from app.tickets.forms import normalize_ticket_filters, validate_ticket_creation_payload
from app.models import (
    AssignmentHistory,
    Category,
    StatusHistory,
    Ticket,
    TicketAccessRevocation,
    TicketHistory,
    User,
)


def _utc_now():
    return datetime.now(timezone.utc)


def generate_unique_ticket_reference(now: datetime | None = None) -> str:
    """Generate a unique human-readable ticket reference like TKT-20261212-A1B2C3."""

    stamp = (now or _utc_now()).strftime("%Y%m%d")
    while True:
        suffix = secrets.token_hex(3).upper()
        reference = f"TKT-{stamp}-{suffix}"
        if Ticket.query.filter_by(ticket_reference=reference).first() is None:
            return reference


def create_ticket_submission(
    requester: User,
    title: str | None,
    description: str | None,
    category: str | None,
    priority: str | None = None,
):
    """Create a new ticket in OPEN state with MEDIUM priority and initial history."""

    if not requester or not getattr(requester, "is_active", False):
        return None, "An active account is required to submit a ticket."

    if not is_requester(requester) and requester.role not in (ROLE_ADMIN, ROLE_TECHNICIAN):
        return None, "You are not permitted to submit tickets."

    payload, error = validate_ticket_creation_payload(
        title=title,
        description=description,
        category=category,
        priority=None,
    )
    if error:
        return None, error

    category = Category.query.filter(
        db.func.lower(Category.name) == payload["category"].lower(),
        Category.is_active.is_(True),
    ).first()

    if category is None:
        return None, "Invalid or inactive ticket category selected."

    reference = generate_unique_ticket_reference()

    ticket = Ticket(
        ticket_reference=reference,
        title=payload["title"],
        description=payload["description"],
        category=category.name,
        category_id=category.id,
        priority="MEDIUM",
        status="OPEN",
        created_by=requester.id,
        assigned_to=None,
        is_archived=False,
    )
    db.session.add(ticket)
    db.session.flush()

    history_entry = TicketHistory(
        ticket_id=ticket.id,
        changed_by=requester.id,
        event_type="CREATED",
        old_value=None,
        new_value="OPEN",
        explanation=f"Category={category.name}, Priority=MEDIUM",
    )
    status_entry = StatusHistory(
        ticket_id=ticket.id,
        changed_by=requester.id,
        from_status=None,
        to_status="OPEN",
        reason="Ticket created",
    )
    record_audit_event(
        action="TICKET_CREATED",
        actor=requester,
        target_type="Ticket",
        target_id=ticket.id,
        new_values={
            "status": "OPEN",
            "category": category.name,
            "priority": "MEDIUM",
            "ticket_reference": reference,
        },
        reason="Ticket created",
        details=f"Reference={reference}, Priority=MEDIUM",
    )

    db.session.add_all([history_entry, status_entry])
    db.session.commit()
    return ticket, None


def get_ticket_by_id(ticket_id: int) -> Ticket | None:
    return db.session.get(Ticket, ticket_id)


def get_ticket_by_reference(ticket_reference: str) -> Ticket | None:
    clean_ref = (ticket_reference or "").strip().upper()
    if not clean_ref:
        return None
    return Ticket.query.filter_by(ticket_reference=clean_ref).first()


def list_tickets_for_actor(
    actor: User,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    query_text: str | None = None,
    only_unassigned: bool = False,
    include_archived: bool = False,
):
    """Return tickets visible to `actor` applying validated filters."""

    if not actor or not getattr(actor, "is_active", False):
        return []

    filters = normalize_ticket_filters(
        status=status,
        priority=priority,
        category=category,
        query_text=query_text,
    )
    query = Ticket.query

    if not include_archived:
        query = query.filter(Ticket.is_archived.is_(False))

    if actor.role == ROLE_USER:
        query = query.filter(Ticket.created_by == actor.id)
    elif actor.role == ROLE_TECHNICIAN:
        if only_unassigned:
            query = query.filter(
                Ticket.assigned_to.is_(None),
                Ticket.status == "OPEN",
            )
        else:
            retained_ticket_ids = (
                db.session.query(AssignmentHistory.ticket_id)
                .filter(
                    AssignmentHistory.from_technician_id == actor.id,
                    ~db.session.query(TicketAccessRevocation.id)
                    .filter(
                        TicketAccessRevocation.ticket_id
                        == AssignmentHistory.ticket_id,
                        TicketAccessRevocation.user_id == actor.id,
                    )
                    .exists(),
                )
            )

            query = query.filter(
                (Ticket.assigned_to == actor.id)
                | (
                    Ticket.assigned_to.is_(None)
                    & (Ticket.status == "OPEN")
                )
                | (
                    Ticket.id.in_(retained_ticket_ids)
                    & (Ticket.assigned_to != actor.id)
                )
            )
    elif actor.role == ROLE_ADMIN and only_unassigned:
        query = query.filter(Ticket.assigned_to.is_(None))

    if filters["status"]:
        query = query.filter(Ticket.status == filters["status"])
    if filters["priority"]:
        query = query.filter(Ticket.priority == filters["priority"])
    if filters["category"]:
        query = query.filter(Ticket.category == filters["category"])
    if filters["q"]:
        pattern = f"%{filters['q']}%"
        query = query.filter(
            Ticket.ticket_reference.ilike(pattern)
            | Ticket.title.ilike(pattern)
            | Ticket.description.ilike(pattern)
        )

    return query.order_by(Ticket.created_at.desc(), Ticket.id.desc()).all()
