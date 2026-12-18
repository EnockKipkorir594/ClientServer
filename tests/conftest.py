
import pytest

from werkzeug.security import generate_password_hash

from app import create_app
from app.config import Config
from app.models import Category, db, User


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False


@pytest.fixture
def app(tmp_path):
    db_file = tmp_path / "test_helpdesk.db"

    class FileTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_file}"

    flask_app = create_app(FileTestConfig)

    with flask_app.app_context():
        db.create_all()

        category_names = (
            "Hardware",
            "Software",
            "Network and Connectivity",
            "Accounts and Access",
            "Email and Collaboration",
            "Printers and Peripherals",
            "Security and Malware",
            "Other",
        )

        db.session.add_all(
            Category(name=name, is_active=True)
            for name in category_names
        )
        db.session.commit()

        test_users = [
            User(
                full_name="Admin User",
                email="admin@test.local",
                password_hash=generate_password_hash("AdminPass123!"),
                role="ADMIN",
                is_active=True,
            ),
            User(
                full_name="Tech One",
                email="tech1@test.local",
                password_hash=generate_password_hash("TechPass123!"),
                role="TECHNICIAN",
                is_active=True,
            ),
            User(
                full_name="Tech Two",
                email="tech2@test.local",
                password_hash=generate_password_hash("TechPass123!"),
                role="TECHNICIAN",
                is_active=True,
            ),
        ]

        db.session.add_all(test_users)
        db.session.commit()

        yield flask_app

        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def extract_csrf_token(html: str) -> str:
    marker = 'name="csrf_token" value="'
    start = html.find(marker)

    if start == -1:
        return
    start += len(marker)
    end = html.find('"', start)

    assert end != -1, "Unterminated CSRF token value"

    return html[start:end]


def post_form(client, get_url: str, post_url: str, data: dict):
    page = client.get(get_url)

    assert page.status_code == 200, (
        f"Expected 200 on GET {get_url}, got {page.status_code}"
    )

    token = extract_csrf_token(page.get_data(as_text=True))

    payload = dict(data)
    payload["csrf_token"] = token

    return client.post(
        post_url,
        data=payload,
        follow_redirects=True,
    )


def login_as(client, email: str, password: str):
    return post_form(
        client,
        "/auth/login",
        "/auth/login",
        {
            "email": email,
            "password": password,
        },
    )


def register_user(client, full_name: str, email: str, password: str):
    return post_form(
        client,
        "/auth/register",
        "/auth/register",
        {
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )