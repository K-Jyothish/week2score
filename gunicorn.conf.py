"""Gunicorn settings (used automatically: gunicorn wsgi:app)."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# PDF processing runs in a background thread inside the worker, so use threads
# rather than many processes on small instances.
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()
# Don't log query strings (they never carry secrets here, but keep logs lean)
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(b)s %(L)ss'
