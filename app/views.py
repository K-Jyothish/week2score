"""HTML pages. They are thin shells; data comes from the JSON API via fetch()."""
from flask import Blueprint, abort, render_template

from .extensions import db
from .models import QuizSession, UploadSession
from .security import owner_id

bp = Blueprint("views", __name__)


def _owned_upload(upload_id):
    up = db.session.get(UploadSession, upload_id)
    if not up or up.owner_id != owner_id():
        abort(404, "This upload doesn't exist, has expired, or belongs to another browser.")
    return up


def _owned_quiz(sid):
    s = db.session.get(QuizSession, sid)
    if not s or s.owner_id != owner_id():
        abort(404, "This practice session doesn't exist or belongs to another browser.")
    return s


@bp.get("/")
def landing():
    return render_template("landing.html")


@bp.get("/upload")
def upload():
    owner_id()
    return render_template("upload.html")


@bp.get("/u/<upload_id>")
def dashboard(upload_id):
    up = _owned_upload(upload_id)
    return render_template("dashboard.html", upload_id=up.id)


@bp.get("/u/<upload_id>/review")
def review(upload_id):
    up = _owned_upload(upload_id)
    return render_template("review.html", upload_id=up.id)


@bp.get("/quiz/<sid>")
def quiz(sid):
    s = _owned_quiz(sid)
    return render_template("quiz.html", quiz_id=s.id)


@bp.get("/quiz/<sid>/results")
def results(sid):
    s = _owned_quiz(sid)
    return render_template("results.html", quiz_id=s.id)


@bp.get("/library")
def library():
    owner_id()
    return render_template("library.html")


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html")
