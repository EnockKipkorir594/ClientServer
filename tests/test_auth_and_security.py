
from app.models import User, ServerSession
from tests.conftest import login_as, post_form, register_user


def test_registration_login_logout_and_password_hashing(app, client):
    # Register a requester.
    resp = register_user(
        client,
        "Alice Requester",
        "alice@test.local",
        "AlicePass123!",
    )

    assert resp.status_code == 200
    assert "Account created" in resp.get_data(as_text=True)

    # Verify the account and password hash.
    with app.app_context():
        user = User.query.filter_by(
            email="alice@test.local"
        ).first()

        assert user is not None
        assert user.role == "USER"
        assert user.password_hash != "AlicePass123!"
        assert "AlicePass123!" not in user.password_hash

    # Duplicate registration must be rejected.
    dup = register_user(
        client,
        "Alice Duplicate",
        "alice@test.local",
        "AlicePass123!",
    )

    assert "already exists" in dup.get_data(as_text=True)

    # Login successfully.
    login_response = login_as(
        client,
        "alice@test.local",
        "AlicePass123!",
    )

    assert login_response.status_code == 200
    assert "Alice Requester" in login_response.get_data(as_text=True)

    # Confirm a server-side session was created.
    with app.app_context():
        user = User.query.filter_by(
            email="alice@test.local"
        ).first()

        server_session = ServerSession.query.filter_by(
            user_id=user.id,
            revoked_at=None,
        ).first()

        assert server_session is not None
        assert server_session.session_token_hash
        assert len(server_session.session_token_hash) == 64

    # Logout using the existing login page to obtain a CSRF token.
    logout_response = post_form(
        client,
        "/auth/login",
        "/auth/logout",
        {},
    )

    assert logout_response.status_code == 200, (
    logout_response.get_data(as_text=True)
    )
    assert "Sign In" in logout_response.get_data(as_text=True)

    # Verify the server-side session was revoked.
    with app.app_context():
        server_session = ServerSession.query.filter_by(
            user_id=user.id
        ).first()

        assert server_session.revoked_at is not None
        assert server_session.revoke_reason == "LOGOUT"


def test_csrf_required_on_login_post(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    response = client.post(
        "/auth/login",
        data={
            "email": "admin@test.local",
            "password": "AdminPass123!",
        },
        follow_redirects=False,
    )

    assert response.status_code == 400


def test_invalid_login_is_rejected(client):
    response = login_as(
        client,
        "admin@test.local",
        "WrongPassword123!",
    )

    assert response.status_code == 200
    assert "Invalid email or password" in response.get_data(as_text=True)
