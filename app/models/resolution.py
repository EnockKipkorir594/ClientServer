from app.extensions import db
from app.models.ticket import utc_now


class Resolution(db.Model):
    __tablename__ = "resolutions"

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    submitted_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    summary = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    response = db.relationship(
        "ResolutionResponse",
        back_populates="resolution",
        uselist=False,
        lazy=True,
    )


class ResolutionResponse(db.Model):
    __tablename__ = "resolution_responses"

    id = db.Column(db.Integer, primary_key=True)
    resolution_id = db.Column(
        db.Integer,
        db.ForeignKey("resolutions.id"),
        unique=True,
        nullable=False,
    )
    ticket_id = db.Column(db.Integer, db.ForeignKey("tickets.id"), nullable=False)
    responded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    decision = db.Column(db.String(20), nullable=False)
    explanation = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    resolution = db.relationship("Resolution", back_populates="response")
