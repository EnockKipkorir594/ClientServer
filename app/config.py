

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    """Base application configuration."""

    SECRET_KEY = os.environ.get("SECRET_KEY")

    SQLALCHEMY_DATABASE_URI = (
        f"sqlite:///{BASE_DIR / 'instance' / 'helpdesk.db'}"
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    WTF_CSRF_ENABLED = True

    # Server-side authentication session settings
    SESSION_IDLE_TIMEOUT_SECONDS = 30 * 60

    # Login throttling settings
    LOGIN_MAX_FAILED_ATTEMPTS = 5
    LOGIN_THROTTLE_SECONDS = 15 * 60

    # Attachment upload settings (SRS FR-27..FR-29)
    UPLOAD_FOLDER = str(BASE_DIR / "instance" / "uploads" / "ticket_attachments")
    MAX_ATTACHMENT_SIZE_BYTES = 10 * 1024 * 1024
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024 + 64 * 1024
    MAX_ATTACHMENTS_PER_TICKET = 5
    ALLOWED_ATTACHMENT_EXTENSIONS = {"pdf", "jpg", "jpeg", "png"}


class DevelopmentConfig(Config):
    """Configuration for local development."""

    DEBUG = True


class TestingConfig(Config):
    """Configuration for automated tests."""

    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"


class ProductionConfig(Config):
    """Configuration for production deployment."""

    DEBUG = False
    SESSION_COOKIE_SECURE = True

