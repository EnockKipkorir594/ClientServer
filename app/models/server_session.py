from datetime import datetime, timezone

from app.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class ServerSession(db.Model):
    __tablename__ = "server_sessions"

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    session_token_hash = db.Column(
        db.String(64),
        nullable=False,
        unique=True,
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    last_activity_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    expires_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )

    revoked_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True,
    )

    revoke_reason = db.Column(
        db.String(255),
        nullable=True,
    )

    user = db.relationship(
        "User",
        back_populates="sessions",
    )

    __table_args__ = (
        db.Index(
            "ix_server_sessions_user_revoked",
            "user_id",
            "revoked_at",
        ),
    )

    def __repr__(self):
        return f"<ServerSession {self.id}>"