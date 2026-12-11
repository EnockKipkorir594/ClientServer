
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import ServerSession, User


def utc_now():
    return datetime.now(timezone.utc)

def ensure_utc(value):
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)

def normalize_email(email):
    return email.strip().lower()


def hash_session_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def register_requester(full_name, email, password, confirm_password):
    full_name = full_name.strip()
    email = normalize_email(email)

    if not full_name or not email or not password:
        return None, "All fields are required."

    if password != confirm_password:
        return None, "Passwords do not match."

    if len(password) < 8:
        return None, "Password must contain at least 8 characters."

    existing_user = db.session.scalar(
        select(User).where(func.lower(User.email) == email)
    )

    if existing_user:
        return None, "An account with this email already exists."

    user = User(
        full_name=full_name,
        email=email,
        password_hash=generate_password_hash(password),
        role="USER",
        is_active=True,
    )

    try:
        db.session.add(user)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return user, None


def authenticate_user(email, password):
    email = normalize_email(email)

    user = db.session.scalar(
        select(User).where(func.lower(User.email) == email)
    )

    if user is None:
        return None, "Invalid email or password."

    now = utc_now()

    if not user.is_active:
        return None, "Invalid email or password."

    if (
    user.login_throttled_until
    and ensure_utc(user.login_throttled_until) > now
    ):
        return None, "Too many failed attempts. Please try again later."

    if not check_password_hash(user.password_hash, password):
        user.failed_login_count += 1

        max_attempts = current_app.config[
            "LOGIN_MAX_FAILED_ATTEMPTS"
        ]

        if user.failed_login_count >= max_attempts:
            throttle_seconds = current_app.config[
                "LOGIN_THROTTLE_SECONDS"
            ]

            user.login_throttled_until = (
                now + timedelta(seconds=throttle_seconds)
            )

            user.failed_login_count = 0

        db.session.commit()

        return None, "Invalid email or password."

    user.failed_login_count = 0
    user.login_throttled_until = None

    db.session.commit()

    return user, None


def create_server_session(user):
    now = utc_now()

    raw_token = secrets.token_urlsafe(32)

    session_record = ServerSession(
        user_id=user.id,
        session_token_hash=hash_session_token(raw_token),
        created_at=now,
        last_activity_at=now,
        expires_at=now + timedelta(
            seconds=current_app.config[
                "SESSION_IDLE_TIMEOUT_SECONDS"
            ]
        ),
    )

    db.session.add(session_record)
    db.session.commit()

    return raw_token


def validate_server_session(raw_token):
    if not raw_token:
        return None

    token_hash = hash_session_token(raw_token)

    session_record = db.session.scalar(
        select(ServerSession).where(
            ServerSession.session_token_hash == token_hash
        )
    )

    if session_record is None:
        return None

    now = utc_now()

    if session_record.revoked_at is not None:
        return None
        
    if ensure_utc(session_record.expires_at) <= now:
        return None
       

    user = db.session.get(User, session_record.user_id)

    if user is None or not user.is_active:
        return None

    timeout = current_app.config["SESSION_IDLE_TIMEOUT_SECONDS"]

    session_record.last_activity_at = now
    session_record.expires_at = now + timedelta(seconds=timeout)

    db.session.commit()

    return user


def revoke_server_session(raw_token, reason="LOGOUT"):
    if not raw_token:
        return False

    token_hash = hash_session_token(raw_token)

    session_record = db.session.scalar(
        select(ServerSession).where(
            ServerSession.session_token_hash == token_hash
        )
    )

    if session_record is None or session_record.revoked_at is not None:
        return False

    session_record.revoked_at = utc_now()
    session_record.revoke_reason = reason

    db.session.commit()

    return True


def revoke_all_user_sessions(user_id, reason):
    now = utc_now()

    active_sessions = db.session.scalars(
        select(ServerSession).where(
            ServerSession.user_id == user_id,
            ServerSession.revoked_at.is_(None),
        )
    ).all()

    for session_record in active_sessions:
        session_record.revoked_at = now
        session_record.revoke_reason = reason

    db.session.commit()

    return len(active_sessions)
