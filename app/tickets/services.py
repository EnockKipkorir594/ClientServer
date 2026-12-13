from datetime import datetime, timezone
import secrets

from app.extensions import db
from app.models import AuditLog, Category, StatusHistory, Ticket, TicketHistory, User
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER, is_requester
from app.tickets.forms import normalize_ticket_filters, validate_ticket_creation_payload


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


def _resolve_or_create_category_id(category_name: str) -> int | None:
    existing = Category.query.filter_by(name=category_name).first()
    if existing:
        return existing.id
    cat = Category(name=category_name, is_active=True)
    db.session.add(cat)
    db.session.flush()
    return cat.id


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

    reference = generate_unique_ticket_reference()
    category_id = _resolve_or_create_category_id(payload["category"])
    ticket = Ticket(
        ticket_reference=reference,
        title=payload["title"],
        description=payload["description"],
        category=payload["category"],
        category_id=category_id,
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
        explanation=f"Category={payload['category']}, Priority=MEDIUM",
    )
    status_entry = StatusHistory(
        ticket_id=ticket.id,
        changed_by=requester.id,
        from_status=None,
        to_status="OPEN",
        reason="Ticket created",
    )
    audit = AuditLog(
        actor_id=requester.id,
        action="TICKET_CREATED",
        target_type="Ticket",
        target_id=ticket.id,
        details=f"Reference={reference}, Priority=MEDIUM",
    )
    db.session.add_all([history_entry, status_entry, audit])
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
            query = query.filter(Ticket.assigned_to.is_(None), Ticket.status == "OPEN")
        else:
            query = query.filter(
                (Ticket.assigned_to == actor.id)
                | ((Ticket.assigned_to.is_(None)) & (Ticket.status == "OPEN"))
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
