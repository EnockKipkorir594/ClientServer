
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Category, Ticket
from app.services.audit_service import record_audit_event


def _validate_category_name(name: str):
    clean_name = (name or "").strip()

    if not clean_name:
        return None, "Category name is required."

    if len(clean_name) > 80:
        return None, "Category name cannot exceed 80 characters."

    return clean_name, None


def _is_active_admin(admin):
    return bool(
        admin
        and admin.is_active
        and admin.role == "ADMIN"
    )


def list_categories():
    return Category.query.order_by(
        Category.is_active.desc(),
        Category.name.asc(),
    ).all()


def create_category(admin, name: str):
    if not _is_active_admin(admin):
        return None, "Only administrators can manage categories.", 403

    clean_name, error = _validate_category_name(name)
    if error:
        return None, error, 400

    duplicate = Category.query.filter(
        func.lower(Category.name) == clean_name.lower()
    ).first()

    if duplicate:
        return None, "A category with that name already exists.", 400

    category = Category(name=clean_name, is_active=True)

    try:
        db.session.add(category)
        db.session.flush()

        record_audit_event(
            action="CATEGORY_CREATED",
            actor=admin,
            target_type="Category",
            target_id=category.id,
            new_values={
                "name": category.name,
                "is_active": category.is_active,
            },
            reason="Administrator created a ticket category.",
        )

        db.session.commit()

    except IntegrityError:
        db.session.rollback()
        return None, "A category with that name already exists.", 400

    except Exception:
        db.session.rollback()
        raise

    return category, None, 201


def rename_category(admin, category_id: int, name: str):
    if not _is_active_admin(admin):
        return None, "Only administrators can manage categories.", 403

    category = db.session.get(Category, category_id)
    if category is None:
        return None, "Category not found.", 404

    clean_name, error = _validate_category_name(name)
    if error:
        return None, error, 400

    duplicate = Category.query.filter(
        func.lower(Category.name) == clean_name.lower(),
        Category.id != category.id,
    ).first()

    if duplicate:
        return None, "A category with that name already exists.", 400

    try:
        old_name = category.name
        category.name = clean_name

        # Keep the legacy text field synchronized for historical tickets.
        Ticket.query.filter_by(category_id=category.id).update(
            {"category": clean_name},
            synchronize_session=False,
        )

        if old_name != clean_name:
            record_audit_event(
                action="CATEGORY_RENAMED",
                actor=admin,
                target_type="Category",
                target_id=category.id,
                old_values={"name": old_name},
                new_values={"name": clean_name},
                reason="Administrator renamed a ticket category.",
            )

        db.session.commit()

    except IntegrityError:
        db.session.rollback()
        return None, "A category with that name already exists.", 400

    except Exception:
        db.session.rollback()
        raise

    return category, None, 200


def deactivate_category(admin, category_id: int):
    if not _is_active_admin(admin):
        return None, "Only administrators can manage categories.", 403

    category = db.session.get(Category, category_id)
    if category is None:
        return None, "Category not found.", 404

    if not category.is_active:
        return category, None, 200

    try:
        category.is_active = False

        record_audit_event(
            action="CATEGORY_DEACTIVATED",
            actor=admin,
            target_type="Category",
            target_id=category.id,
            old_values={"is_active": True},
            new_values={"is_active": False},
            reason="Administrator deactivated a ticket category.",
        )

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return category, None, 200
