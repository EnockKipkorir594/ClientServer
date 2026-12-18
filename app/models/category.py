from sqlalchemy import func

from app.extensions import db
from app.models.ticket import utc_now


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        db.Index(
            "uq_categories_name_lower",
            func.lower(name),
            unique=True,
        ),
    )
