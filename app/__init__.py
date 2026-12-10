<<<<<<< HEAD
import click
from dotenv import load_dotenv
from flask import Flask, g, session
from flask_wtf.csrf import CSRFProtect
from app.config import Config
from app.models import User, db

csrf = CSRFProtect()


def create_app(config_class=Config):
    load_dotenv()
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    csrf.init_app(app)

    @app.before_request
    def load_current_user():
        user_id = session.get("user_id")
        if user_id:
            user = db.session.get(User, user_id)
            if user and user.is_active:
                g.current_user = user
                return
            session.clear()
        g.current_user = None

    from app.routes.admin import admin_bp
    from app.routes.auth import auth_bp
    from app.routes.main import main_bp
    from app.routes.tickets import tickets_bp

    app.register_blueprint(admin_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(tickets_bp)

    @app.get("/health")
    def health():
        return {"status": "ok"}, 200

    @app.cli.command("init-db")
    def init_db_command():
        with app.app_context():
            db.create_all()
        print("Initialized database tables.")

    @app.cli.command("create-staff")
    @click.option("--name", required=True, help="Full name of the staff user.")
    @click.option("--email", required=True, help="Email address of the staff user.")
    @click.option("--password", required=True, prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option(
        "--role",
        required=True,
        type=click.Choice(["ADMIN", "TECHNICIAN"], case_sensitive=False),
        help="Staff role: ADMIN or TECHNICIAN.",
    )
    def create_staff_command(name: str, email: str, password: str, role: str):
        from app.services.admin_service import provision_staff_user

        with app.app_context():
            user, error = provision_staff_user(
                full_name=name,
                email=email,
                password=password,
                role=role,
            )
            if error:
                click.echo(f"Error: {error}", err=True)
                raise SystemExit(1)
            click.echo(f"Created {user.role} account for {user.full_name} ({user.email}).")

    return app
=======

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
>>>>>>> a24aead (feat: project setup and application factory wiring.)
