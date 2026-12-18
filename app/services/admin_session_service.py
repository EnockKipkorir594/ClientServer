
from datetime import datetime, timezone

from sqlalchemy import select

from app.extensions import db
from app.models import ServerSession, User
from app.auth.services import ensure_utc
from app.services.audit_service import record_audit_event


def _is_active_admin(admin):
    return bool(
        admin
        and admin.is_active
        and admin.role == "ADMIN"
    )


def list_user_active_sessions(admin, target_user_id):
    if not _is_active_admin(admin):
        return None, "Only active administrators can manage sessions.", 403

    target = db.session.get(User, target_user_id)

    if target is None:
        return None, "User not found.", 404

    if target.id == admin.id:
        return None, "You can only manage another user's sessions.", 400

    sessions = db.session.scalars(
        select(ServerSession)
        .where(
            ServerSession.user_id == target.id,
            ServerSession.revoked_at.is_(None),
            ServerSession.expires_at > datetime.now(timezone.utc),
        )
        .order_by(ServerSession.last_activity_at.desc())
    ).all()

    return sessions, None, 200


def revoke_user_session(
    admin,
    target_user_id,
    session_id,
    reason,
):
    if not _is_active_admin(admin):
        return None, "Only active administrators can manage sessions.", 403

    target = db.session.get(User, target_user_id)

    if target is None:
        return None, "User not found.", 404

    if target.id == admin.id:
        return None, "You can only manage another user's sessions.", 400

    clean_reason = (reason or "").strip()

    if not clean_reason:
        return None, "A reason is required for session revocation.", 400

    if len(clean_reason) > 500:
        return None, "Reason cannot exceed 500 characters.", 400

    session_record = db.session.scalar(
        select(ServerSession).where(
            ServerSession.id == session_id,
            ServerSession.user_id == target.id,
        )
    )

    if session_record is None:
        return None, "Session not found for this user.", 404

    if session_record.revoked_at is not None:
        return None, "This session has already been revoked.", 400

    now = datetime.now(timezone.utc)
    expires_at = ensure_utc(session_record.expires_at)

    if expires_at <= now:
        return None, "This session has already expired.", 400

    try:
        old_values = {
            "revoked_at": None,
            "revoke_reason": session_record.revoke_reason,
        }

        session_record.revoked_at = now
        session_record.revoke_reason = "ADMIN_REVOKED"

        record_audit_event(
            action="ADMIN_SESSION_REVOKED",
            actor=admin,
            target_type="ServerSession",
            target_id=session_record.id,
            old_values=old_values,
            new_values={
                "revoked_at": now.isoformat(),
                "revoke_reason": "ADMIN_REVOKED",
                "user_id": target.id,
            },
            reason=clean_reason,
        )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return session_record, None, 200
