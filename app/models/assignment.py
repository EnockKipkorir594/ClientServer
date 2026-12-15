from app.extensions import db
from app.models.ticket import utc_now


class AssignmentHistory(db.Model):
    __tablename__ = "assignment_history"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    changed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    from_technician_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    to_technician_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    action_type = db.Column(db.String(40), nullable=False)
    reason = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)
