from datetime import datetime

from sqlalchemy import select

from app.extensions import db
from app.models import AuditLog


def record_audit_event(
    action: str,
    actor=None,
    target_type: str | None = None,
    target_id: int | None = None,
    old_values: dict | None = None,
    new_values: dict | None = None,
    reason: str | None = None,
    details: str | None = None,
):
    """
    Add an audit event to the current transaction.

    This function deliberately does not commit.
    The calling business operation owns the transaction.
    """

    if not isinstance(action, str) or not action.strip():
        raise ValueError("Audit action is required.")

    if actor is not None and getattr(actor, "id", None) is None:
        raise ValueError("Audit actor must be a persisted user.")

    event = AuditLog(
        actor_id=actor.id if actor is not None else None,
        actor_type="USER" if actor is not None else "SYSTEM",
        action=action.strip().upper(),
        target_type=target_type,
        target_id=target_id,
        old_values=old_values,
        new_values=new_values,
        reason=reason,
        details=details,
    )

    db.session.add(event)
    return event

def list_audit_events(
    admin,
    action: str | None = None,
    actor_id: int | None = None,
    actor_type: str | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = 1,
    per_page: int = 25,
):
    """Return paginated audit events to active administrators only."""

    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only active administrators can view audit logs."

    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1

    try:
        per_page = min(100, max(1, int(per_page)))
    except (TypeError, ValueError):
        per_page = 25

    query = select(AuditLog)

    if action:
        query = query.where(AuditLog.action == action.strip().upper())

    if actor_type:
        query = query.where(
            AuditLog.actor_type == actor_type.strip().upper()
        )

    if actor_id is not None:
        query = query.where(AuditLog.actor_id == actor_id)

    if target_type:
        query = query.where(
            AuditLog.target_type == target_type.strip()
        )

    if target_id is not None:
        query = query.where(AuditLog.target_id == target_id)

    if date_from:
        query = query.where(AuditLog.created_at >= date_from)

    if date_to:
        query = query.where(AuditLog.created_at <= date_to)

    query = query.order_by(
        AuditLog.created_at.desc(),
        AuditLog.id.desc(),
    )

    pagination = db.paginate(
        query,
        page=page,
        per_page=per_page,
        error_out=False,
    )

    return pagination, None