from app.extensions import db
from app.models.ticket import utc_now


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)

    actor_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
    )

    actor_type = db.Column(
        db.String(20),
        nullable=False,
        default="USER",
    )

    action = db.Column(db.String(80), nullable=False)
    target_type = db.Column(db.String(60), nullable=True)
    target_id = db.Column(db.Integer, nullable=True)

    old_values = db.Column(db.JSON, nullable=True)
    new_values = db.Column(db.JSON, nullable=True)
    reason = db.Column(db.Text, nullable=True)

    # Retained for compatibility with existing audit records.
    details = db.Column(db.Text, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        db.Index("ix_audit_logs_created_at", "created_at"),
        db.Index("ix_audit_logs_action", "action"),
        db.Index("ix_audit_logs_actor_id", "actor_id"),
        db.Index(
            "ix_audit_logs_target",
            "target_type",
            "target_id",
        ),
    )
