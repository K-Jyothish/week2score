"""REST API (JSON). Every endpoint is scoped to the caller's anonymous owner id.

Errors always look like {"error": {"code": "...", "message": "..."}}.
Resources owned by someone else return 404, the same as ones that don't exist,
so ids can't be probed.
"""
from __future__ import annotations

import io

from flask import Blueprint, current_app, jsonify, request, send_file

from .extensions import db
from .models import Asset, Assignment, Bookmark, Question, QuizSession, UploadSession
from .security import ApiError, check_csrf, get_json, owner_id, rate_limited
from .services import processing, quiz, review

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.before_request
def _guard():
    check_csrf()


# ------------------------------------------------------------------ lookups (ownership enforced)
def my_upload(upload_id):
    up = db.session.get(UploadSession, upload_id)
    if not up or up.owner_id != owner_id():
        raise ApiError("Upload not found", 404, "not_found")
    return up


def my_question(qid):
    q = db.session.get(Question, qid)
    if not q or q.assignment.upload.owner_id != owner_id():
        raise ApiError("Question not found", 404, "not_found")
    return q


def my_assignment(aid):
    a = db.session.get(Assignment, aid)
    if not a or a.upload.owner_id != owner_id():
        raise ApiError("Assignment not found", 404, "not_found")
    return a


def my_session(sid):
    s = db.session.get(QuizSession, sid)
    if not s or s.owner_id != owner_id():
        raise ApiError("Session not found", 404, "not_found")
    return s


def int_list(v, field):
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(i, int) for i in v):
        raise ApiError(f"{field} must be a list of ids", 400, "bad_ids")
    return v


# ------------------------------------------------------------------ uploads
def upload_summary(up, detail=False):
    data = {"id": up.id, "title": up.title, "status": up.status, "progress": up.progress, "message": up.message,
            "created_at": up.created_at.isoformat() + "Z",
            "expires_at": up.expires_at.isoformat() + "Z" if up.expires_at else None,
            "assignment_count": len(up.assignments),
            "question_count": sum(len(a.questions) for a in up.assignments)}
    if detail:
        last = quiz.last_attempts_by_assignment(owner_id(), up) if up.status == "ready" else {}
        data["files"] = [{"filename": f.filename, "pages": f.pages, "status": f.status, "message": f.message}
                         for f in up.files]
        data["assignments"] = []
        for a in up.assignments:
            s = review.assignment_summary(a)
            s["last_attempt"] = last.get(a.id)
            data["assignments"].append(s)
        data["bookmark_count"] = len(quiz.bookmark_questions(owner_id(), up)) if up.status == "ready" else 0
    return data


@bp.post("/uploads")
@rate_limited("RATE_LIMIT_UPLOAD")
def create_upload():
    files = [f for f in request.files.getlist("files") if f and f.filename]
    cfg = current_app.config
    if not files:
        raise ApiError("Choose at least one PDF or ZIP file", 400, "no_files")
    if len(files) > cfg["MAX_UPLOAD_FILES"]:
        raise ApiError(f"Too many files at once (limit {cfg['MAX_UPLOAD_FILES']}). Put them in a ZIP instead.",
                       400, "too_many_files")
    for f in files:
        if not f.filename.lower().endswith((".pdf", ".zip")):
            raise ApiError(f"{f.filename}: only PDF and ZIP files are accepted", 400, "bad_type")
    oid = owner_id()
    if UploadSession.query.filter_by(owner_id=oid).count() >= cfg["MAX_UPLOADS_PER_OWNER"]:
        raise ApiError("You have reached the upload limit. Delete an old upload first.", 409, "upload_quota")
    work, saved = processing.save_incoming(files, cfg.get("TEMP_DIR"))
    up = UploadSession(owner_id=oid, title=files[0].filename[:200], status="queued",
                       message="Waiting to start…")
    db.session.add(up)
    db.session.commit()
    processing.start_processing(current_app._get_current_object(), up.id, work, saved)
    return jsonify(upload_summary(db.session.get(UploadSession, up.id))), 202


@bp.get("/uploads")
def list_uploads():
    ups = UploadSession.query.filter_by(owner_id=owner_id()).order_by(UploadSession.created_at.desc()).all()
    return jsonify({"uploads": [upload_summary(u) for u in ups]})


@bp.get("/uploads/<upload_id>")
def get_upload(upload_id):
    return jsonify(upload_summary(my_upload(upload_id), detail=True))


@bp.delete("/uploads/<upload_id>")
def delete_upload(upload_id):
    up = my_upload(upload_id)
    if up.status in ("queued", "processing"):
        raise ApiError("Please wait until processing has finished", 409, "busy")
    processing.delete_upload(up)
    return jsonify({"deleted": True})


@bp.patch("/uploads/<upload_id>")
def rename_upload(upload_id):
    up = my_upload(upload_id)
    title = str(get_json().get("title", "")).strip()
    if not title:
        raise ApiError("Title can't be empty", 422, "bad_title")
    up.title = title[:200]
    db.session.commit()
    return jsonify(upload_summary(up))


# ------------------------------------------------------------------ review / verification
@bp.get("/uploads/<upload_id>/review")
def get_review(upload_id):
    up = my_upload(upload_id)
    return jsonify({"upload": upload_summary(up), "assignments": [review.review_assignment(a) for a in up.assignments]})


@bp.patch("/questions/<int:qid>")
def patch_question(qid):
    q = my_question(qid)
    review.update_question(q, get_json())
    return jsonify(review.review_question(q))


@bp.post("/assignments/<int:aid>/reorder")
def reorder_questions(aid):
    a = my_assignment(aid)
    review.reorder(a, int_list(get_json().get("question_ids"), "question_ids"))
    return jsonify(review.review_assignment(a))


@bp.patch("/assignments/<int:aid>")
def rename_assignment(aid):
    a = my_assignment(aid)
    name = str(get_json().get("name", "")).strip()
    if not name:
        raise ApiError("Name can't be empty", 422, "bad_name")
    a.name = name[:200]
    db.session.commit()
    return jsonify(review.assignment_summary(a))


@bp.post("/uploads/<upload_id>/approve-all")
def approve_all(upload_id):
    return jsonify({"approved": review.approve_all(my_upload(upload_id))})


@bp.get("/assets/<asset_id>")
def get_asset(asset_id):
    a = db.session.get(Asset, asset_id)
    if not a:
        raise ApiError("Not found", 404, "not_found")
    up = db.session.get(UploadSession, a.upload_id)
    if not up or up.owner_id != owner_id(create=False):
        raise ApiError("Not found", 404, "not_found")
    resp = send_file(io.BytesIO(a.data), mimetype=a.mime, max_age=0)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


# ------------------------------------------------------------------ quizzes
@bp.post("/quizzes")
@rate_limited("RATE_LIMIT_API")
def create_quiz():
    data = get_json()
    up = my_upload(str(data.get("upload_id", "")))
    if up.status != "ready":
        raise ApiError("This upload is not ready yet", 409, "not_ready")
    mode = data.get("mode", "practice")
    source = data.get("source", "custom")
    a_ids = int_list(data.get("assignment_ids"), "assignment_ids")
    valid_a = {a.id for a in up.assignments}
    if any(i not in valid_a for i in a_ids):
        raise ApiError("Unknown assignment", 404, "not_found")
    if source == "bookmarks":
        questions = quiz.bookmark_questions(owner_id(), up)
        title = "Bookmarked questions"
    else:
        rc = data.get("random_count")
        if rc not in (None, ""):
            try:
                rc = int(rc)
            except (TypeError, ValueError):
                raise ApiError("random_count must be a number", 422, "bad_count")
        questions = quiz.select_questions(up, a_ids, int_list(data.get("question_ids"), "question_ids"),
                                          rc or None, bool(data.get("shuffle_questions")))
        names = [a.name for a in up.assignments if a.id in set(a_ids)] if a_ids else ["All assignments"]
        title = names[0] if len(names) == 1 else f"{len(names)} assignments"
        if rc:
            title = f"{len(questions)} random questions · {title}"
    tl = data.get("time_limit_minutes")
    time_limit = None
    if mode == "exam" and tl not in (None, "", 0, "0"):
        try:
            tl = float(tl)
        except (TypeError, ValueError):
            raise ApiError("Time limit must be a number of minutes", 422, "bad_time")
        if not 1 <= tl <= 600:
            raise ApiError("Time limit must be between 1 and 600 minutes", 422, "bad_time")
        time_limit = int(tl * 60)
    s = quiz.create_session(owner_id(), up, questions, mode, f"{up.title} · {title}", time_limit, source,
                            {"assignment_ids": a_ids, "random_count": data.get("random_count"),
                             "shuffle_questions": bool(data.get("shuffle_questions"))})
    return jsonify({"id": s.id}), 201


@bp.get("/quizzes/<sid>")
def get_quiz(sid):
    s = my_session(sid)
    return jsonify(quiz.session_state(s, owner_id()))


@bp.get("/quizzes/<sid>/items/<int:pos>")
def get_item(sid, pos):
    s = my_session(sid)
    quiz.enforce_timer(s)
    it = quiz.get_item(s, pos)
    bm = {b.question_id for b in Bookmark.query.filter_by(owner_id=owner_id()).all()}
    return jsonify(quiz.public_item(s, it, bm))


def _item_response(s, it):
    bm = {b.question_id for b in Bookmark.query.filter_by(owner_id=owner_id()).all()}
    return jsonify({"item": quiz.public_item(s, it, bm), "time_remaining": quiz.time_remaining(s),
                    "status": s.status})


@bp.put("/quizzes/<sid>/items/<int:pos>/answer")
@rate_limited("RATE_LIMIT_API")
def save_answer(sid, pos):
    s = my_session(sid)
    it = quiz.get_item(s, pos)
    quiz.save_answer(s, it, get_json())
    return _item_response(s, it)


@bp.delete("/quizzes/<sid>/items/<int:pos>/answer")
def clear_answer(sid, pos):
    s = my_session(sid)
    it = quiz.get_item(s, pos)
    quiz.clear_answer(s, it)
    return _item_response(s, it)


@bp.post("/quizzes/<sid>/items/<int:pos>/check")
@rate_limited("RATE_LIMIT_API")
def check(sid, pos):
    s = my_session(sid)
    it = quiz.get_item(s, pos)
    data = request.get_json(silent=True) or {}
    if data and not it.checked:
        quiz.save_answer(s, it, data)
    quiz.check_answer(s, it)
    return _item_response(s, it)


@bp.post("/quizzes/<sid>/items/<int:pos>/state")
def item_state(sid, pos):
    """Mark for review / visited."""
    s = my_session(sid)
    it = quiz.get_item(s, pos)
    data = get_json()
    if s.status == "active":
        if "marked" in data:
            it.marked = bool(data["marked"])
        if data.get("visited"):
            it.visited = True
        db.session.commit()
    return jsonify(quiz.item_flags(it))


@bp.post("/quizzes/<sid>/submit")
def submit_quiz(sid):
    s = my_session(sid)
    results = quiz.submit(s)
    return jsonify({"status": s.status, "results": results})


@bp.get("/quizzes/<sid>/results")
def get_results(sid):
    s = my_session(sid)
    quiz.enforce_timer(s)
    if s.status != "submitted":
        raise ApiError("Results are available after you submit", 409, "not_submitted")
    return jsonify({"id": s.id, "title": s.title, "mode": s.mode, "upload_id": s.upload_id,
                    "submitted_at": s.submitted_at.isoformat() + "Z", "results": s.results})


@bp.post("/quizzes/<sid>/retry")
def retry(sid):
    s = my_session(sid)
    which = str((request.get_json(silent=True) or {}).get("which", "all"))
    new = quiz.retry_session(owner_id(), s, which)
    return jsonify({"id": new.id}), 201


@bp.delete("/quizzes/<sid>")
def delete_quiz(sid):
    s = my_session(sid)
    db.session.delete(s)
    db.session.commit()
    return jsonify({"deleted": True})


@bp.get("/history")
def get_history():
    return jsonify({"attempts": quiz.history(owner_id(), request.args.get("upload_id"))})


# ------------------------------------------------------------------ bookmarks
@bp.put("/bookmarks/<int:qid>")
def add_bookmark(qid):
    q = my_question(qid)
    if not Bookmark.query.filter_by(owner_id=owner_id(), question_id=q.id).first():
        db.session.add(Bookmark(owner_id=owner_id(), question_id=q.id))
        db.session.commit()
    return jsonify({"bookmarked": True})


@bp.delete("/bookmarks/<int:qid>")
def remove_bookmark(qid):
    q = my_question(qid)
    Bookmark.query.filter_by(owner_id=owner_id(), question_id=q.id).delete()
    db.session.commit()
    return jsonify({"bookmarked": False})

