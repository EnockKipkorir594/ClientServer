from app.auth.services import revoke_all_user_sessions
from app.models import ROLES, User, db
from app.services.auth_service import hash_password


def provision_staff_user(full_name: str, email: str, password: str, role: str):
    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip().lower()
    clean_role = (role or "").strip().upper()

    if not clean_name:
        return None, "Full name is required."
    if not clean_email or "@" not in clean_email:
        return None, "A valid email address is required."
    if not password or len(password) < 8:
        return None, "Password must be at least 8 characters long."
    if clean_role not in ("ADMIN", "TECHNICIAN"):
        return None, "Staff role must be ADMIN or TECHNICIAN."
    if User.query.filter_by(email=clean_email).first():
        return None, "An account with that email already exists."

    user = User(
        full_name=clean_name,
        email=clean_email,
        password_hash=hash_password(password),
        role=clean_role,
        is_active=True,
    )
    db.session.add(user)
    db.session.commit()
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

    role_changed = target.role != clean_role
    target.role = clean_role
    if role_changed:
        revoke_all_user_sessions(target.id, reason="ROLE_CHANGED")
    db.session.commit()
    return target, None, 200


def update_user_status(admin: User, target_user_id: int, is_active: bool):
    if not admin or not admin.is_active or admin.role != "ADMIN":
        return None, "Only administrators can change account status.", 403

    target = db.session.get(User, target_user_id)
    if not target:
        return None, "User not found.", 404

    if target.id == admin.id and not is_active:
        return None, "You cannot deactivate your own active session account.", 400

    next_active = bool(is_active)
    status_changed = target.is_active != next_active
    target.is_active = next_active
    if status_changed and not next_active:
        revoke_all_user_sessions(target.id, reason="ACCOUNT_DEACTIVATED")
    db.session.commit()
    return target, None, 200
