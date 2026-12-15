from datetime import datetime, timezone

from app.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class Ticket(db.Model):
    __tablename__ = "tickets"

    id = db.Column(db.Integer, primary_key=True)
    ticket_reference = db.Column(db.String(32), unique=True, nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(60), nullable=False)
    category_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "categories.id",
            name="fk_tickets_category_id_categories",
        ),
        nullable=True,
    )
    priority = db.Column(db.String(20), nullable=False, default="MEDIUM")
    status = db.Column(db.String(20), nullable=False, default="OPEN")
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    assigned_to = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    resolution = db.Column(db.Text, nullable=True)
    is_archived = db.Column(db.Boolean, nullable=False, default=False)
    archived_at = db.Column(db.DateTime(timezone=True), nullable=True)
    archived_by = db.Column(
        db.Integer,
        db.ForeignKey(
            "users.id",
            name="fk_tickets_archived_by_users",
        ),
        nullable=True,
    )
    archive_reason = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    requester = db.relationship("User", foreign_keys=[created_by], lazy=True)
    technician = db.relationship("User", foreign_keys=[assigned_to], lazy=True)
    archiver = db.relationship("User", foreign_keys=[archived_by], lazy=True)
    category_rel = db.relationship("Category", foreign_keys=[category_id], lazy=True)
    comments = db.relationship(
        "Comment",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="Comment.created_at",
        lazy=True,
    )
    history = db.relationship(
        "TicketHistory",
        back_populates="ticket",
        cascade="all, delete-orphan",
        order_by="TicketHistory.created_at",
        lazy=True,
    )
    status_history = db.relationship(
        "StatusHistory",
        cascade="all, delete-orphan",
        order_by="StatusHistory.id",
        lazy=True,
    )
    attachments = db.relationship(
        "Attachment",
        cascade="all, delete-orphan",
        order_by="Attachment.id",
        lazy=True,
    )
