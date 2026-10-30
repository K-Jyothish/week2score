"""Upload processing job: intake -> parse each PDF -> store in the database.

Runs in a background thread (or inline in tests). Temporary files live in a
private directory with a random name and are always deleted at the end; the
original PDFs are never kept.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import threading
from datetime import timedelta

from flask import current_app

from ..extensions import db
from ..models import Asset, Assignment, Option, Question, UploadedFile, UploadSession, now
from ..processing.archive import Limits, UploadError, intake
from ..processing.pipeline import FAILED, process_pdf

log = logging.getLogger(__name__)


def save_incoming(files, temp_root=None):
    """Write werkzeug FileStorage objects into a fresh private temp dir.
    Returns (work_dir, [(original_name, path)])."""
    work = tempfile.mkdtemp(prefix="ppp-", dir=temp_root)
    raw = os.path.join(work, "raw")
    os.makedirs(raw)
    saved = []
    for i, f in enumerate(files):
        name = os.path.basename((f.filename or "").replace("\\", "/"))[:200] or f"file{i}"
        path = os.path.join(raw, f"in{i}")
        f.save(path)
        saved.append((name, path))
    return work, saved


def start_processing(app, upload_id, work_dir, saved):
    if app.config.get("PROCESS_IN_BACKGROUND"):
        t = threading.Thread(target=_run, args=(app, upload_id, work_dir, saved), daemon=True,
                             name=f"process-{upload_id}")
        t.start()
    else:
        _run(app, upload_id, work_dir, saved)


def _run(app, upload_id, work_dir, saved):
    with app.app_context():
        try:
            run_job(upload_id, work_dir, saved)
        except Exception:  # never leave an upload stuck in "processing"
            log.exception("processing failed for upload %s", upload_id)
            db.session.rollback()
            up = db.session.get(UploadSession, upload_id)
            if up:
                up.status, up.message = "failed", "Something went wrong while processing. Please try again."
                db.session.commit()
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            db.session.remove()


def _set(up, progress=None, message=None, status=None):
    if progress is not None:
        up.progress = progress
    if message is not None:
        up.message = message
    if status is not None:
        up.status = status
    db.session.commit()


def tidy_title(names, courses, pdf_paths=()):
    """Course title from the PDFs, else the ZIP's single top folder, else the file name."""
    for c in courses:
        if c:
            return c[:200]
    tops = {p.replace("\\", "/").split("/")[0] for p in pdf_paths if "/" in p.replace("\\", "/")}
    tops.discard("")
    tops.discard(".")
    tops.discard("..")
    if len(tops) == 1 and len(pdf_paths) > 1:
        top = re.sub(r"[_]+", " ", tops.pop()).strip()
        if top:
            return top[:200]
    if len(names) == 1:
        return re.sub(r"\.(zip|pdf)$", "", names[0], flags=re.I)[:200]
    return "My assignments"


def run_job(upload_id, work_dir, saved):
    cfg = current_app.config
    limits = Limits.from_config(cfg)
    up = db.session.get(UploadSession, upload_id)
    _set(up, 2, "Checking your files…", "processing")
    try:
        res = intake(saved, work_dir, limits)
    except UploadError as e:
        _set(up, 100, str(e), "failed")
        return

    pos = 0
    for name, reason in res.skipped:
        db.session.add(UploadedFile(upload_id=up.id, position=pos, filename=name[-300:], status="skipped",
                                    message=reason))
        pos += 1
    db.session.commit()

    total_pages, courses, n = 0, [], len(res.pdfs)
    assignment_pos = 0
    for i, (display, path) in enumerate(res.pdfs):
        _set(up, 5 + int(90 * i / max(n, 1)), f"Reading {os.path.basename(display)} ({i + 1} of {n})…")
        doc = process_pdf(display, path, limits)
        total_pages += doc["pages"]
        f = UploadedFile(upload_id=up.id, position=pos, filename=doc["filename"][-300:], pages=doc["pages"],
                         status=doc["status"] if doc["status"] in ("ok", FAILED, "unsupported") else "ok",
                         message=doc["message"])
        pos += 1
        db.session.add(f)
        db.session.flush()
        if total_pages > limits.max_total_pages:
            f.status, f.message = "skipped", f"total page limit ({limits.max_total_pages}) reached"
            db.session.commit()
            continue
        if doc["status"] == FAILED:
            db.session.commit()
            continue
        courses.append(doc["course"])
        a = Assignment(upload_id=up.id, file_id=f.id, position=assignment_pos,
                       name=(doc["name"] or doc["filename"])[:200], source_filename=doc["filename"][-300:],
                       pages=doc["pages"], warnings=doc["warnings"])
        assignment_pos += 1
        db.session.add(a)
        db.session.flush()
        for p in doc["previews"]:
            db.session.add(Asset(upload_id=up.id, assignment_id=a.id, kind="page", page=p["page"],
                                 width=p["width"], data=p["png"]))
        for qpos, q in enumerate(doc["questions"]):
            store_question(up.id, a, qpos, q)
        db.session.commit()

    # Same name twice (e.g. two "Week 1" PDFs from different courses) -> add the file name
    seen = {}
    for a in up.assignments:
        seen.setdefault(a.name, []).append(a)
    for name, group in seen.items():
        if len(group) > 1:
            for a in group:
                a.name = f"{name} ({os.path.splitext(a.source_filename)[0][:60]})"

    up.title = tidy_title([s[0] for s in saved], courses, [d for d, _ in res.pdfs])
    up.expires_at = now() + timedelta(days=cfg["UPLOAD_RETENTION_DAYS"])
    if not up.assignments:
        _set(up, 100, "No questions could be extracted from these files.", "failed")
    else:
        qn = sum(len(a.questions) for a in up.assignments)
        _set(up, 100, f"Found {qn} questions in {len(up.assignments)} assignment(s).", "ready")


def store_question(upload_id, assignment, qpos, q):
    answer = q["answer"]
    qu = Question(assignment_id=assignment.id, position=qpos, number=q["number"], qtype=q["type"],
                  text=q["question"], explanation=q["explanation"], status=q["status"],
                  warnings=q["warnings"], answer_source=q["answer_source"],
                  shuffle_mode=q.get("shuffle_mode", "shuffle"), source_page=q["page"])
    if q["type"] == "numeric" and isinstance(answer, dict):
        qu.answer_value, qu.answer_min, qu.answer_max = answer["value"], answer["min"], answer["max"]
    db.session.add(qu)
    db.session.flush()
    correct = set(answer) if isinstance(answer, list) else set()
    for opos, o in enumerate(q["options"]):
        db.session.add(Option(question_id=qu.id, position=opos, label=o["label"], text=o["text"],
                              is_correct=o["label"] in correct, pinned=o.get("pinned", False),
                              ref_labels=o.get("ref_labels"), ref_template=o.get("ref_template")))
    for kind, figs in (("question_figure", q["question_figures"]), ("explanation_figure", q["explanation_figures"])):
        for fpos, fig in enumerate(figs):
            db.session.add(Asset(upload_id=upload_id, assignment_id=assignment.id, question_id=qu.id, kind=kind,
                                 page=fig.get("page", q["page"]), position=fpos, width=fig["width"],
                                 data=fig["png"]))


def delete_upload(up):
    """Remove an upload and everything derived from it (attempts and bookmarks included)."""
    from ..models import Bookmark, QuizItem, QuizSession
    qids = [q.id for a in up.assignments for q in a.questions]
    sids = [s.id for s in QuizSession.query.filter_by(upload_id=up.id).all()]
    if sids:
        QuizItem.query.filter(QuizItem.session_id.in_(sids)).delete(synchronize_session=False)
        QuizSession.query.filter(QuizSession.id.in_(sids)).delete(synchronize_session=False)
    if qids:
        Bookmark.query.filter(Bookmark.question_id.in_(qids)).delete(synchronize_session=False)
    db.session.query(Asset).filter(Asset.upload_id == up.id).delete(synchronize_session=False)
    db.session.delete(up)
    db.session.commit()


def cleanup_expired():
    """Delete uploads past their retention date (and anything stuck processing for a day)."""
    cutoff_stuck = now() - timedelta(days=1)
    expired = UploadSession.query.filter(
        db.or_(UploadSession.expires_at < now(),
               db.and_(UploadSession.status.in_(["queued", "processing"]),
                       UploadSession.created_at < cutoff_stuck))).all()
    for up in expired:
        delete_upload(up)
    return len(expired)
