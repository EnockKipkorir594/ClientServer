from app.extensions import db
from app.models import (
    AssignmentHistory,
    Comment,
    Ticket,
    TicketAccessRevocation,
    User,
)
from app.models.ticket import utc_now
from app.notifications.services import (
    COMMENT_INTERNAL_NOTIFICATION_TYPE,
    COMMENT_PUBLIC_NOTIFICATION_TYPE,
    create_notification,
    format_comment_notification_message,
    resolve_comment_notification_recipients,
)
from app.services.audit_service import record_audit_event
from app.services.permissions import (
    ROLE_ADMIN,
    ROLE_TECHNICIAN,
    ROLE_USER,
    can_view_ticket,
)

VISIBILITY_PUBLIC = "PUBLIC"
VISIBILITY_INTERNAL = "INTERNAL"
VALID_VISIBILITIES = (VISIBILITY_PUBLIC, VISIBILITY_INTERNAL)
MAX_COMMENT_LENGTH = 5000


def can_comment_on_ticket(user: User | None, ticket: Ticket | None) -> bool:
    """Return True if ``user`` may post a comment/note on ``ticket``."""
    if not user or not getattr(user, "is_active", False) or ticket is None:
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

    # Explicit revocation blocks retained commenting access.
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


def visible_comments_for_user(user: User | None, ticket: Ticket | None) -> list[Comment]:
    """Return comments visible to ``user`` on ``ticket``, hiding internal notes from requesters."""
    if not can_view_ticket(user, ticket):
        return []

    if user.role == ROLE_USER:
        return [
            comment
            for comment in ticket.comments
            if (comment.visibility or VISIBILITY_PUBLIC) == VISIBILITY_PUBLIC
        ]

    return list(ticket.comments)


def get_comment_for_user(
    user: User | None,
    ticket: Ticket | None,
    comment_id: int,
) -> Comment | None:
    """Fetch a single comment only if ``user`` is permitted to view it."""
    if not can_view_ticket(user, ticket):
        return None

    comment = Comment.query.filter_by(id=comment_id, ticket_id=ticket.id).first()
    if comment is None:
        return None

    if user.role == ROLE_USER and (comment.visibility or VISIBILITY_PUBLIC) != VISIBILITY_PUBLIC:
        return None

    return comment


def add_comment(
    ticket: Ticket,
    author: User,
    body: str | None,
    raw_visibility: str | None = VISIBILITY_PUBLIC,
) -> tuple[Comment | None, str | None]:
    """Create an append-only comment or internal note and stage notifications atomically.

    Comment body text is never written into notification messages or audit logs
    so internal notes cannot leak through secondary channels.
    """
    if not can_comment_on_ticket(author, ticket):
        return None, "You are not authorized to comment on this ticket."

    cleaned_body = (body or "").strip()
    if not cleaned_body:
        return None, "Comment cannot be empty."

    if len(cleaned_body) > MAX_COMMENT_LENGTH:
        return None, f"Comment must be {MAX_COMMENT_LENGTH} characters or fewer."

    if author.role == ROLE_USER:
        # Never trust client-supplied visibility for requesters.
        visibility = VISIBILITY_PUBLIC
    else:
        normalized = (raw_visibility or VISIBILITY_PUBLIC).strip().upper()
        if normalized not in VALID_VISIBILITIES:
            return None, "Invalid comment visibility selected."
        visibility = normalized

    comment = Comment(
        ticket_id=ticket.id,
        user_id=author.id,
        comment=cleaned_body,
        visibility=visibility,
    )
    recipient_ids = resolve_comment_notification_recipients(
        ticket=ticket,
        author=author,
        visibility=visibility,
    )
    notification_type = (
        COMMENT_INTERNAL_NOTIFICATION_TYPE
        if visibility == VISIBILITY_INTERNAL
        else COMMENT_PUBLIC_NOTIFICATION_TYPE
    )
    message = format_comment_notification_message(ticket, visibility)

    try:
        db.session.add(comment)
        db.session.flush()
        ticket.updated_at = utc_now()

        for recipient_id in recipient_ids:
            create_notification(
                user_id=recipient_id,
                ticket_id=ticket.id,
                message=message,
                notification_type=notification_type,
            )

        record_audit_event(
            action="INTERNAL_NOTE_ADDED" if visibility == VISIBILITY_INTERNAL else "COMMENT_ADDED",
            actor=author,
            target_type="Ticket",
            target_id=ticket.id,
            new_values={
                "comment_id": comment.id,
                "visibility": visibility,
                "recipient_count": len(recipient_ids),
            },
            details=f"Visibility={visibility}; CommentID={comment.id}",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return comment, None
