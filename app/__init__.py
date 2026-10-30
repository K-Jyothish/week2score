"""PDF Practice Platform - Flask application factory."""
from __future__ import annotations

import logging
import os
import time

from flask import Flask, jsonify, render_template, request
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .extensions import db
from .security import ApiError, csrf_token, error_response, security_headers

APP_NAME = "PracticeForge"

_last_cleanup = {"t": 0.0}


@event.listens_for(Engine, "connect")
def _sqlite_fk(dbapi_conn, _):
    """Enforce foreign keys (ON DELETE CASCADE) on SQLite too."""
    if type(dbapi_conn).__module__.startswith("sqlite3"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


def create_app(config_object=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_object)
    os.makedirs(app.instance_path, exist_ok=True)
    logging.basicConfig(level=app.config.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if not os.environ.get("SECRET_KEY") and not app.config.get("TESTING"):
        app.logger.warning("SECRET_KEY is not set - sessions will reset on every restart. Set it in production.")

    db.init_app(app)
    from . import models  # noqa: F401 - register tables before create_all
    with app.app_context():
        db.create_all()

    from .api import bp as api_bp
    from .views import bp as views_bp
    app.register_blueprint(api_bp)
    app.register_blueprint(views_bp)

    app.after_request(security_headers)
    app.jinja_env.globals.update(csrf_token=csrf_token, app_name=APP_NAME)

    @app.before_request
    def _periodic_cleanup():
        """Delete expired uploads at most every 10 minutes (no cron needed on small hosts)."""
        if app.config.get("TESTING"):
            return
        if time.monotonic() - _last_cleanup["t"] > 600:
            _last_cleanup["t"] = time.monotonic()
            try:
                from .services.processing import cleanup_expired
                n = cleanup_expired()
                if n:
                    app.logger.info("cleanup: removed %d expired upload(s)", n)
            except Exception:  # cleanup must never break a request
                db.session.rollback()
                app.logger.exception("cleanup failed")

    @app.get("/healthz")
    def health():
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({"status": "ok"})
        except Exception:
            return jsonify({"status": "error", "database": "unreachable"}), 503

    def wants_json():
        return request.path.startswith("/api/") or request.path == "/healthz"

    @app.errorhandler(ApiError)
    def _api_error(e):
        return error_response(e.message, e.status, e.code)

    @app.errorhandler(RequestEntityTooLarge)
    def _too_large(e):
        mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return error_response(f"The upload is too large. The limit is {mb} MB in total.", 413, "too_large")

    @app.errorhandler(HTTPException)
    def _http_error(e):
        if wants_json():
            return error_response(e.description or e.name, e.code, e.name.lower().replace(" ", "_"))
        return render_template("error.html", code=e.code, title=e.name, message=e.description), e.code

    @app.errorhandler(Exception)
    def _unhandled(e):
        db.session.rollback()
        app.logger.exception("unhandled error on %s %s", request.method, request.path)
        if wants_json():
            return error_response("Something went wrong on our side. Please try again.", 500, "server_error")
        return render_template("error.html", code=500, title="Something went wrong",
                               message="Please try again in a moment."), 500

    @app.cli.command("cleanup")
    def cleanup_cmd():
        """Delete expired uploads now."""
        from .services.processing import cleanup_expired
        print(f"Removed {cleanup_expired()} expired upload(s)")

    return app
