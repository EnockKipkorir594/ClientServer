from app.extensions import db
from app.models.ticket import utc_now


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=True)
    notification_type = db.Column(
        db.String(40),
        nullable=False,
        default="GENERAL",
        server_default="GENERAL",
    )
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)

    recipient = db.relationship("User", lazy=True)
    ticket = db.relationship("Ticket", lazy=True)

    __table_args__ = (
        db.Index("ix_notifications_user_id", "user_id"),
        db.Index("ix_notifications_user_is_read", "user_id", "is_read"),
    )
