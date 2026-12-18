from app.auth.services import revoke_all_user_sessions
from app.models import ROLES, User, db
from app.services.auth_service import hash_password
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from app.services.audit_service import record_audit_event
import re


def provision_staff_user(
    admin: User,
    full_name: str,
    email: str,
    password: str,
    role: str,
):
    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only administrators can provision staff accounts."

    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip().lower()
    clean_role = (role or "").strip().upper()

    if not clean_name:
        return None, "Full name is required."

    if len(clean_name) > 120:
        return None, "Full name cannot exceed 120 characters."

    if (
        len(clean_email) > 255
        or not re.fullmatch(
            r"[^@\s]+@[^@\s]+\.[^@\s]+",
            clean_email,
        )
    ):
        return None, "A valid email address is required."

    if not isinstance(password, str) or len(password) < 8:
        return None, "Password must be at least 8 characters long."

    if clean_role not in ("ADMIN", "TECHNICIAN"):
        return None, "Staff role must be ADMIN or TECHNICIAN."

    existing = db.session.scalar(
        db.select(User).where(func.lower(User.email) == clean_email)
    )

    if existing:
        return None, "An account with that email already exists."

    user = User(
        full_name=clean_name,
        email=clean_email,
        password_hash=hash_password(password),
        role=clean_role,
        is_active=True,
    )

    try:
        db.session.add(user)
        db.session.flush()

        record_audit_event(
            action="STAFF_ACCOUNT_CREATED",
            actor=admin,
            target_type="User",
            target_id=user.id,
            new_values={
                "email": user.email,
                "role": user.role,
                "is_active": user.is_active,
            },
            reason="Administrator provisioned a staff account.",
        )

        db.session.commit()

    except IntegrityError:
        db.session.rollback()
        return None, "An account with that email already exists."

    except Exception:
        db.session.rollback()
        raise

    return user, None


def list_all_users():
    return User.query.order_by(User.id.asc()).all()


def update_user_role(admin: User, target_user_id: int, new_role: str):
    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only administrators can change user roles.", 403

    target = db.session.get(User, target_user_id)
    if not target:
        return None, "User not found.", 404

    clean_role = (new_role or "").strip().upper()
    if clean_role not in ROLES:
        return None, "Invalid role selected.", 400

    if target.id == admin.id and clean_role != "ADMIN":
        return None, "You cannot remove your own ADMIN role.", 400

    try:
        old_role = target.role
        role_changed = old_role != clean_role
        target.role = clean_role

        if role_changed:
            revoked_count = revoke_all_user_sessions(
                target.id,
                reason="ROLE_CHANGED",
            )

            record_audit_event(
                action="USER_ROLE_CHANGED",
                actor=admin,
                target_type="User",
                target_id=target.id,
                old_values={"role": old_role},
                new_values={
                    "role": clean_role,
                    "sessions_revoked": revoked_count,
                },
                reason="Administrator changed the user's role.",
            )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return target, None, 200


def update_user_status(
    admin: User,
    target_user_id: int,
    is_active: bool,
    reason: str,
):
    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only administrators can change account status.", 403

    target = db.session.get(User, target_user_id)
    if not target:
        return None, "User not found.", 404

    if not isinstance(is_active, bool):
        return None, "Account status must be a Boolean value.", 400

    next_active = is_active

    if target.id == admin.id and not next_active:
        return None, "You cannot deactivate your own active session account.", 400

    clean_reason = (reason or "").strip()

    if not clean_reason:
        return None, "A reason is required for account status changes.", 400

    if len(clean_reason) > 500:
        return None, "Reason cannot exceed 500 characters.", 400

    try:
        old_active = target.is_active
        status_changed = old_active != next_active
        target.is_active = next_active

        if status_changed:
            revoked_count = 0

            if not next_active:
                revoked_count = revoke_all_user_sessions(
                    target.id,
                    reason="ACCOUNT_DEACTIVATED",
                )

            record_audit_event(
                action="USER_ACCOUNT_STATUS_CHANGED",
                actor=admin,
                target_type="User",
                target_id=target.id,
                old_values={"is_active": old_active},
                new_values={
                    "is_active": next_active,
                    "sessions_revoked": revoked_count,
                },
                reason=clean_reason,
            )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return target, None, 200
