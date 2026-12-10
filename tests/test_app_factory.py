from app import create_app


def test_create_app_with_testing_config():
    app = create_app("testing")

    assert app.testing is True

    assert (
        app.config["SQLALCHEMY_DATABASE_URI"]
        == "sqlite:///:memory:"
    )

    assert app.config["WTF_CSRF_ENABLED"] is False

    assert "sqlalchemy" in app.extensions
