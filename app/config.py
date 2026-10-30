"""Configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
import secrets


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def database_url():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return "sqlite:///" + os.path.join(os.path.abspath(os.path.dirname(os.path.dirname(__file__))),
                                           "instance", "app.db")
    # Render/Heroku give postgres:// or postgresql://; SQLAlchemy needs the psycopg 3 driver name
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    SQLALCHEMY_DATABASE_URI = database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Cookies: anonymous owner token lives in the signed session cookie
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 90  # 90 days

    # Uploads
    MAX_CONTENT_LENGTH = _int("MAX_UPLOAD_MB", 60) * 1024 * 1024
    MAX_UPLOAD_FILES = _int("MAX_UPLOAD_FILES", 20)          # files picked in the browser
    LIMIT_MAX_FILES = _int("MAX_PDFS_PER_UPLOAD", 40)        # PDFs after ZIP extraction
    LIMIT_MAX_PDF_BYTES = _int("MAX_PDF_MB", 30) * 1024 * 1024
    LIMIT_MAX_PAGES_PER_PDF = _int("MAX_PAGES_PER_PDF", 80)
    LIMIT_MAX_TOTAL_PAGES = _int("MAX_TOTAL_PAGES", 600)
    LIMIT_MAX_ZIP_MEMBERS = _int("MAX_ZIP_MEMBERS", 500)
    LIMIT_MAX_ZIP_UNCOMPRESSED = _int("MAX_ZIP_UNCOMPRESSED_MB", 250) * 1024 * 1024
    LIMIT_MAX_COMPRESSION_RATIO = _int("MAX_COMPRESSION_RATIO", 120)
    TEMP_DIR = os.environ.get("TEMP_DIR") or None   # None = system temp
    UPLOAD_RETENTION_DAYS = _int("UPLOAD_RETENTION_DAYS", 30)
    MAX_UPLOADS_PER_OWNER = _int("MAX_UPLOADS_PER_OWNER", 25)
    PROCESS_IN_BACKGROUND = os.environ.get("PROCESS_IN_BACKGROUND", "1") == "1"

    # Rate limits: (requests, seconds) per client IP
    RATE_LIMIT_UPLOAD = (_int("RATE_UPLOADS_PER_HOUR", 12), 3600)
    RATE_LIMIT_API = (_int("RATE_API_PER_MINUTE", 240), 60)
    RATE_LIMIT_ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "1") == "1"

    # Numeric answers: accepted if within the PDF's range, widened by these tolerances
    NUMERIC_ABS_TOLERANCE = float(os.environ.get("NUMERIC_ABS_TOLERANCE", "1e-9"))
    NUMERIC_REL_TOLERANCE = float(os.environ.get("NUMERIC_REL_TOLERANCE", "0"))

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
    TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    PROCESS_IN_BACKGROUND = False
    RATE_LIMIT_ENABLED = False
