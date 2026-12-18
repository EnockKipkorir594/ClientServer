
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models import Category, Ticket, User
from app.services.category_service import (
    create_category,
    deactivate_category,
    rename_category,
)
from app.services.permissions import ROLE_USER
from app.tickets.services import create_ticket_submission
from app.auth.services import create_server_session


def make_user(email, role="USER", is_active=True):
    user = User(
        full_name="Category Test User",
        email=email,
        password_hash=generate_password_hash("StrongPassword123!"),
        role=role,
        is_active=is_active,
    )
    db.session.add(user)
    db.session.commit()
    return user


def test_create_category_trims_name(app):
    with app.app_context():
        admin = make_user("category.admin1@test.local", "ADMIN")

        category, error, status = create_category(
            admin,
            "  Database Support  ",
        )

        assert error is None
        assert status == 201
        assert category.name == "Database Support"


def test_create_category_rejects_case_insensitive_duplicate(app):
    with app.app_context():
        admin = make_user("category.admin2@test.local", "ADMIN")

        category, error, status = create_category(
            admin,
            "hardware",
        )

        assert category is None
        assert error is not None
        assert status == 400


def test_category_operations_reject_non_admin(app):
    with app.app_context():
        user = make_user("category.user@test.local", ROLE_USER)

        category, error, status = create_category(
            user,
            "Restricted Category",
        )

        assert category is None
        assert status == 403

        category, error, status = rename_category(
            user,
            1,
            "Renamed Category",
        )

        assert category is None
        assert status == 403

        category, error, status = deactivate_category(user, 1)

        assert category is None
        assert status == 403


def test_category_operations_reject_inactive_admin(app):
    with app.app_context():
        admin = make_user(
            "category.inactive@test.local",
            "ADMIN",
            is_active=False,
        )

        category, error, status = create_category(
            admin,
            "Should Not Exist",
        )

        assert category is None
        assert status == 403


def test_rename_category_updates_historical_ticket_labels(app):
    with app.app_context():
        requester = make_user("category.requester1@test.local")
        admin = make_user("category.admin3@test.local", "ADMIN")

        ticket, error = create_ticket_submission(
            requester=requester,
            title="Cannot connect to network",
            description="Network connectivity is unavailable.",
            category="Hardware",
        )

        assert error is None

        category = Category.query.filter_by(name="Hardware").first()
        original_category_id = category.id

        renamed, error, status = rename_category(
            admin,
            category.id,
            "Hardware Support",
        )

        assert error is None
        assert status == 200
        assert renamed.name == "Hardware Support"

        db.session.refresh(ticket)

        assert ticket.category_id == original_category_id
        assert ticket.category == "Hardware Support"


def test_deactivation_preserves_historical_ticket_reference(app):
    with app.app_context():
        requester = make_user("category.requester2@test.local")
        admin = make_user("category.admin4@test.local", "ADMIN")

        ticket, error = create_ticket_submission(
            requester=requester,
            title="Email access problem",
            description="Unable to access the email system.",
            category="Email and Collaboration",
        )

        assert error is None

        category_id = ticket.category_id

        category, error, status = deactivate_category(
            admin,
            category_id,
        )

        assert error is None
        assert status == 200
        assert category.is_active is False

        db.session.refresh(ticket)

        assert ticket.category_id == category_id
        assert db.session.get(Category, category_id) is not None


def test_inactive_category_cannot_be_used_for_new_ticket(app):
    with app.app_context():
        requester = make_user("category.requester3@test.local")
        admin = make_user("category.admin5@test.local", "ADMIN")

        category = Category.query.filter_by(name="Hardware").first()

        deactivated, error, status = deactivate_category(
            admin,
            category.id,
        )

        assert error is None
        assert status == 200

        ticket, error = create_ticket_submission(
            requester=requester,
            title="New hardware problem",
            description="A new hardware issue needs assistance.",
            category="Hardware",
        )

        assert ticket is None
        assert error == "Invalid or inactive ticket category selected."


def test_nonexistent_category_is_not_automatically_created(app):
    with app.app_context():
        requester = make_user("category.requester4@test.local")

        original_count = Category.query.count()

        ticket, error = create_ticket_submission(
            requester=requester,
            title="Unknown category problem",
            description="This category does not exist.",
            category="Unknown Category",
        )

        assert ticket is None
        assert error == "Invalid or inactive ticket category selected."
        assert Category.query.count() == original_count


def _category_login_client(app, email):
    client = app.test_client()

    with app.app_context():
        user = User.query.filter_by(email=email).first()
        assert user is not None
        token = create_server_session(user)

    with client.session_transaction() as session:
        session["server_session_token"] = token

    return client


def test_admin_can_manage_category_through_http_routes(app):
    client = _category_login_client(app, "admin@test.local")

    # Create category through the actual admin endpoint.
    response = client.post(
        "/admin/categories",
        data={"name": "Database Support"},
        follow_redirects=True,
    )

    assert response.status_code == 200

    with app.app_context():
        category = Category.query.filter_by(
            name="Database Support"
        ).first()

        assert category is not None
        assert category.is_active is True
        category_id = category.id

    # Rename through the actual admin endpoint.
    response = client.post(
        f"/admin/categories/{category_id}/rename",
        data={"name": "Database Operations"},
        follow_redirects=True,
    )

    assert response.status_code == 200

    with app.app_context():
        category = db.session.get(Category, category_id)

        assert category is not None
        assert category.name == "Database Operations"
        assert category.is_active is True

    # Deactivate through the actual admin endpoint.
    response = client.post(
        f"/admin/categories/{category_id}/deactivate",
        follow_redirects=True,
    )

    assert response.status_code == 200

    with app.app_context():
        category = db.session.get(Category, category_id)

        assert category is not None
        assert category.name == "Database Operations"
        assert category.is_active is False


def test_non_admin_cannot_manage_categories_through_http_routes(app):
    client = _category_login_client(app, "tech1@test.local")

    with app.app_context():
        original_count = Category.query.count()
        existing_category = Category.query.filter_by(
            name="Hardware"
        ).first()

        assert existing_category is not None
        category_id = existing_category.id
        original_name = existing_category.name
        original_active_status = existing_category.is_active

    responses = [
        client.post(
            "/admin/categories",
            data={"name": "Unauthorized Category"},
        ),
        client.post(
            f"/admin/categories/{category_id}/rename",
            data={"name": "Unauthorized Rename"},
        ),
        client.post(
            f"/admin/categories/{category_id}/deactivate",
        ),
    ]

    for response in responses:
        assert response.status_code in (302, 403)

    with app.app_context():
        assert Category.query.count() == original_count

        category = db.session.get(Category, category_id)

        assert category.name == original_name
        assert category.is_active == original_active_status

        assert Category.query.filter_by(
            name="Unauthorized Category"
        ).first() is None
