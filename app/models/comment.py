from datetime import datetime, timezone

from app.extensions import db


def utc_now():
    return datetime.now(timezone.utc)


class Comment(db.Model):
    __tablename__ = "comments"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    comment = db.Column(db.Text, nullable=False)
    visibility = db.Column(db.String(20), nullable=False, default="PUBLIC")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        db.CheckConstraint(
            "visibility IN ('PUBLIC', 'INTERNAL')",
            name="ck_comments_visibility",
        ),
    )

    ticket = db.relationship("Ticket", back_populates="comments")
    author = db.relationship("User", lazy=True)
