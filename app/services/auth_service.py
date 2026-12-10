from werkzeug.security import check_password_hash, generate_password_hash
from app.models import User, db


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


def register_requester(full_name: str, email: str, password: str, confirm_password: str):
    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip().lower()

    if not clean_name:
        return None, "Full name is required."
    if not clean_email or "@" not in clean_email:
        return None, "A valid email address is required."
    if not password or len(password) < 8:
        return None, "Password must be at least 8 characters long."
    if password != confirm_password:
        return None, "Password confirmation does not match."

    existing = User.query.filter_by(email=clean_email).first()
    if existing:
        return None, "An account with that email already exists."

    user = User(
        full_name=clean_name,
        email=clean_email,
        password_hash=hash_password(password),
        role="USER",
        is_active=True,
    )
    db.session.add(user)
    db.session.commit()
    return user, None


def authenticate_user(email: str, password: str):
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        return None, "Email and password are required."

    user = User.query.filter_by(email=clean_email).first()
    if not user or not verify_password(user.password_hash, password):
        return None, "Invalid email or password."
    if not user.is_active:
        return None, "This account has been deactivated. Contact an administrator."

    return user, None
