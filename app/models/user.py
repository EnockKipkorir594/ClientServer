from datetime import datetime, timezone

from app.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    full_name = db.Column(
        db.String(120),
        nullable=False,
    )

    email = db.Column(
        db.String(255),
        nullable=False,
    )

    password_hash = db.Column(
        db.String(255),
        nullable=False,
    )

    role = db.Column(
        db.String(20),
        nullable=False,
        default="USER",
    )

    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
    )

    failed_login_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )

    login_throttled_until = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    __table_args__ = (
        db.CheckConstraint(
            "role IN ('USER', 'TECHNICIAN', 'ADMIN')",
            name="ck_users_role",
        ),
        db.CheckConstraint(
            "failed_login_count >= 0",
            name="ck_users_failed_login_count",
        ),
        db.Index(
            "uq_users_email_lower",
            db.func.lower(email),
            unique=True,
        ),
    )

    sessions = db.relationship(
        "ServerSession",
        back_populates="user",
    )

    def __repr__(self):
        return f"<User {self.email}>"