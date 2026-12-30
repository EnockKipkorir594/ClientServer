import os

from flask import Flask, g

from app.auth.routes import auth_bp
from app.config import (
    DevelopmentConfig,
    ProductionConfig,
    TestingConfig,
)
from app.extensions import csrf, db, migrate
from app.notifications.routes import notifications_bp
from app.notifications.services import get_unread_count
from app.routes.admin import admin_bp
from app.tickets.routes import reconcile_attachment_storage, tickets_bp
from app.routes.main import main_bp

CONFIGURATIONS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def create_app(config_name=None):
    """Create and configure the Flask application."""

    app = Flask(__name__, instance_relative_config=True)

    if config_name is None:
        config_name = os.environ.get("FLASK_CONFIG", "development")

    if isinstance(config_name, str):
        if config_name not in CONFIGURATIONS:
            raise ValueError(f"Unknown configuration: {config_name}")

        config_class = CONFIGURATIONS[config_name]

    elif isinstance(config_name, type):
        config_class = config_name

    else:
        raise TypeError(
            "config_name must be a configuration name or class."
        )

    app.config.from_object(config_class)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY environment variable must be configured."
        )

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(tickets_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(notifications_bp)
    @app.context_processor
    def inject_unread_notification_count():
        return {
            "unread_notification_count": get_unread_count(
                getattr(g, "current_user", None)
            )
        }
    reconcile_attachment_storage(app)

    @app.get("/health")
    def health_check():
        return {
            "status": "ok",
            "application": "IT Help Desk",
        }, 200

    return app
