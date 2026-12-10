

import os

from flask import Flask

from app.config import (
    DevelopmentConfig,
    ProductionConfig,
    TestingConfig,
)
from app.extensions import db, migrate, login_manager, csrf


CONFIGURATIONS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def create_app(config_name=None):
    """Create and configure the Flask application."""

    app = Flask(__name__, instance_relative_config=True)

    config_name = config_name or os.environ.get(
        "FLASK_CONFIG", "development"
    )

    if config_name not in CONFIGURATIONS:
        raise ValueError(f"Unknown configuration: {config_name}")

    app.config.from_object(CONFIGURATIONS[config_name])

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY environment variable must be configured."
        )

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    login_manager.login_view = "auth.login"


    @app.get("/health")
    def health_check():
    	return {
           "status": "ok",
           "application": "IT Help Desk"
    	}, 200


    return app	

