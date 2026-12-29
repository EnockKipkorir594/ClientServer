import math

from app.extensions import db
from app.models import (
    AssignmentHistory,
    Notification,
    Ticket,
    TicketAccessRevocation,
    User,
)
from app.models.ticket import utc_now
from app.services.permissions import ROLE_ADMIN, ROLE_TECHNICIAN, ROLE_USER

DEFAULT_NOTIFICATION_TYPE = "GENERAL"
COMMENT_PUBLIC_NOTIFICATION_TYPE = "PUBLIC_COMMENT"
COMMENT_INTERNAL_NOTIFICATION_TYPE = "INTERNAL_NOTE"


def _is_active_user(user) -> bool:
    return user is not None and bool(getattr(user, "is_active", False))


def create_notification(
    user_id: int | None,
    ticket_id: int | None,
    message: str,
    notification_type: str = DEFAULT_NOTIFICATION_TYPE,
) -> Notification | None:
    """Stage a notification in the current database transaction.

    Like ``audit_service.record_audit_event``, this helper intentionally does
    not commit so the triggering business operation owns the transaction.
    """
    if not user_id:
        return None

    clean_message = (message or "").strip()
    if not clean_message:
        raise ValueError("Notification message is required.")

    clean_type = (notification_type or DEFAULT_NOTIFICATION_TYPE).strip().upper()
    notification = Notification(
        user_id=user_id,
        ticket_id=ticket_id,
        notification_type=clean_type[:40],
        message=clean_message,
        is_read=False,
    )
    db.session.add(notification)
    return notification


def format_comment_notification_message(ticket: Ticket, visibility: str) -> str:
    """Build a safe notification message without exposing comment body text."""
    if visibility == "INTERNAL":
        return f"New internal note on ticket {ticket.ticket_reference}."
    return f"New public comment on ticket {ticket.ticket_reference}."


def _get_active_retained_technician_ids(ticket_id: int | None) -> set[int]:
    if not ticket_id:
        return set()

    previous_technician_ids = {
        row[0]
        for row in (
            db.session.query(AssignmentHistory.from_technician_id)
            .filter(
                AssignmentHistory.ticket_id == ticket_id,
                AssignmentHistory.from_technician_id.isnot(None),
            )
            .distinct()
            .all()
        )
    }
    if not previous_technician_ids:
        return set()

    revoked_technician_ids = {
        row[0]
        for row in (
            db.session.query(TicketAccessRevocation.user_id)
            .filter_by(ticket_id=ticket_id)
            .all()
        )
    }
    eligible_ids = previous_technician_ids - revoked_technician_ids
    if not eligible_ids:
        return set()

    return {
        row[0]
        for row in (
            db.session.query(User.id)
            .filter(
                User.id.in_(eligible_ids),
                User.role == ROLE_TECHNICIAN,
                User.is_active.is_(True),
            )
            .all()
        )
    }


def _get_active_current_technician_id(ticket: Ticket) -> int | None:
    if not ticket.assigned_to:
        return None
    row = (
        db.session.query(User.id)
        .filter(
            User.id == ticket.assigned_to,
            User.role == ROLE_TECHNICIAN,
            User.is_active.is_(True),
        )
        .first()
    )
    return row[0] if row else None


def _get_active_admin_ids() -> set[int]:
    return {
        row[0]
        for row in (
            db.session.query(User.id)
            .filter(User.role == ROLE_ADMIN, User.is_active.is_(True))
            .all()
        )
    }


def _get_active_requester_id(ticket: Ticket) -> int | None:
    if not ticket.created_by:
        return None
    row = (
        db.session.query(User.id)
        .filter(
            User.id == ticket.created_by,
            User.is_active.is_(True),
        )
        .first()
    )
    return row[0] if row else None


def resolve_comment_notification_recipients(
    ticket: Ticket,
    author: User,
    visibility: str,
) -> set[int]:
    """Resolve active notification recipients for a comment or internal note.

    Routing follows the SRS FR-76–FR-78 / README §9 author-role matrix:
    - Public comment by requester: current technician, admins.
    - Public comment by current technician: requester, admins.
    - Public comment by previous technician: requester, current technician, admins.
    - Public comment by administrator: requester, current technician, retained technicians.
    - Internal note (staff only): administrators, current technician, retained technicians.
      Requesters with role ``USER`` are never notified about internal notes.
    """
    recipient_ids: set[int] = set()
    current_tech_id = _get_active_current_technician_id(ticket)

    if visibility == "INTERNAL":
        if current_tech_id:
            recipient_ids.add(current_tech_id)
        recipient_ids.update(_get_active_retained_technician_ids(ticket.id))
        recipient_ids.update(_get_active_admin_ids())
    elif visibility == "PUBLIC":
        requester_id = _get_active_requester_id(ticket)
        if author.role == ROLE_USER:
            if current_tech_id:
                recipient_ids.add(current_tech_id)
            recipient_ids.update(_get_active_admin_ids())
        elif author.role == ROLE_TECHNICIAN:
            if requester_id:
                recipient_ids.add(requester_id)
            if author.id != ticket.assigned_to and current_tech_id:
                recipient_ids.add(current_tech_id)
            recipient_ids.update(_get_active_admin_ids())
        elif author.role == ROLE_ADMIN:
            if requester_id:
                recipient_ids.add(requester_id)
            if current_tech_id:
                recipient_ids.add(current_tech_id)
            recipient_ids.update(_get_active_retained_technician_ids(ticket.id))

    recipient_ids.discard(author.id)
    return recipient_ids


def can_view_notification(user: User | None, notification: Notification | None) -> bool:
    return (
        _is_active_user(user)
        and notification is not None
        and notification.user_id == user.id
    )


def get_unread_count(user: User | None) -> int:
    if not _is_active_user(user):
        return 0
    return (
        Notification.query.filter_by(user_id=user.id, is_read=False).count()
    )


def list_notifications_for_user(
    user: User,
    *,
    unread_only: bool = False,
    page: int = 1,
    per_page: int = 20,
) -> dict:
    """Return paginated notifications owned strictly by ``user``."""
    if not _is_active_user(user):
        return {
            "items": [],
            "unread_count": 0,
            "total": 0,
            "page": 1,
            "per_page": per_page,
            "pages": 1,
        }

    safe_page = max(1, int(page or 1))
    safe_per_page = min(max(1, int(per_page or 20)), 100)

    unread_count = get_unread_count(user)
    query = Notification.query.filter_by(user_id=user.id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))

    total = query.count()
    pages = max(1, math.ceil(total / safe_per_page)) if total else 1
    if safe_page > pages:
        safe_page = pages

    items = (
        query.order_by(
            Notification.is_read.asc(),
            Notification.created_at.desc(),
            Notification.id.desc(),
        )
        .offset((safe_page - 1) * safe_per_page)
        .limit(safe_per_page)
        .all()
    )
    return {
        "items": items,
        "unread_count": unread_count,
        "total": total,
        "page": safe_page,
        "per_page": safe_per_page,
        "pages": pages,
    }


def mark_notification_read(
    user: User,
    notification_id: int,
) -> tuple[Notification | None, str | None, str | None]:
    """Mark a single notification as read if owned by the active user.

    Returns ``(notification, error_code, error_message)`` where ``error_code``
    is ``None``, ``"UNAUTHORIZED"``, ``"NOT_FOUND"``, or ``"FORBIDDEN"``.
    """
    if not _is_active_user(user):
        return None, "UNAUTHORIZED", "Authentication required."

    notification = db.session.get(Notification, notification_id)
    if notification is None:
        return None, "NOT_FOUND", "Notification not found."

    if notification.user_id != user.id:
        return None, "FORBIDDEN", "You cannot modify another user's notification."

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = utc_now()
        db.session.commit()

    return notification, None, None


def mark_all_notifications_read(user: User) -> tuple[int, str | None]:
    """Mark all unread notifications owned by ``user`` as read."""
    if not _is_active_user(user):
        return 0, "Authentication required."

    unread = Notification.query.filter_by(user_id=user.id, is_read=False).all()
    if not unread:
        return 0, None

    now = utc_now()
    for notification in unread:
        notification.is_read = True
        notification.read_at = now
    db.session.commit()
    return len(unread), None
