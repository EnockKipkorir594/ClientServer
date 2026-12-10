from app.models import User
from tests.conftest import login_as, post_form, register_user


def test_registration_login_logout_and_password_hashing(app, client):
    resp = register_user(client, "Alice Requester", "alice@test.local", "AlicePass123!")
    assert resp.status_code == 200
    assert "Account created" in resp.get_data(as_text=True)

    with app.app_context():
        user = User.query.filter_by(email="alice@test.local").first()
        assert user is not None
        assert user.role == "USER"
        assert user.password_hash != "AlicePass123!"
        assert "AlicePass123!" not in user.password_hash

    dup = register_user(client, "Alice Duplicate", "alice@test.local", "AlicePass123!")
    assert "already exists" in dup.get_data(as_text=True)

    dash = login_as(client, "alice@test.local", "AlicePass123!")
    assert "Alice Requester" in dash.get_data(as_text=True)

    out = post_form(client, "/dashboard", "/auth/logout", {})
    assert "Sign In" in out.get_data(as_text=True)


def test_csrf_required_on_login_post(client):
    resp = client.post(
        "/auth/login",
        data={"email": "admin@test.local", "password": "AdminPass123!"},
        follow_redirects=False,
    )
    assert resp.status_code == 400


def test_admin_routes_protected_from_non_admins(client):
    register_user(client, "Bob User", "bob@test.local", "BobPass123!")
    login_as(client, "bob@test.local", "BobPass123!")

    resp = client.get("/admin/users", follow_redirects=True)
    assert resp.status_code == 200
    assert "not authorized" in resp.get_data(as_text=True).lower()
    assert "Admin User &amp; System Overview" not in resp.get_data(as_text=True)
