"""Quiz engine: attempts, option shuffling, server-side evaluation and results.

Answer protection: ``public_item`` only adds correct answers, explanations and
explanation figures when ``reveal_allowed`` says so - after a practice question
has been checked (which locks it) or after an exam is submitted. Nothing else in
the API reads ``Option.is_correct`` or ``Question.answer_*``.
"""
from __future__ import annotations

import math
import re
import secrets
from flask import current_app

from ..extensions import db
from ..models import Bookmark, QuizItem, QuizSession, now
from ..processing.references import render_reference
from ..security import ApiError

_rng = secrets.SystemRandom()


# ------------------------------------------------------------------ shuffling
def fisher_yates(items, rng=_rng):
    """Unbiased in-place Fisher-Yates shuffle (as in the notebook's practice app)."""
    for i in range(len(items) - 1, 0, -1):
        j = rng.randint(0, i)
        items[i], items[j] = items[j], items[i]
    return items


def shuffled_option_ids(question, rng=_rng):
    """Option ids in display order for a new attempt.

    * shuffle_mode 'keep' -> original order (options refer to each other in a way we can't rewrite)
    * pinned options ("All of the above") keep their original slot; the rest shuffle around them
    """
    opts = sorted(question.options, key=lambda o: o.position)
    ids = [o.id for o in opts]
    if question.shuffle_mode == "keep" or len(opts) < 2:
        return ids
    free_slots = [i for i, o in enumerate(opts) if not o.pinned]
    free_ids = fisher_yates([opts[i].id for i in free_slots], rng)
    for slot, oid in zip(free_slots, free_ids):
        ids[slot] = oid
    return ids


# ------------------------------------------------------------------ numeric answers
def parse_number(raw):
    """Normalise user input: spaces, thousands separators, unicode minus, '1e3', '3/4', '45%'."""
    if raw is None:
        return None
    s = str(raw).strip().replace("−", "-").replace("–", "-").replace(" ", "")
    if not s or len(s) > 40:
        return None
    s = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", s)  # 1,234 -> 1234
    s = s.replace(",", ".")                          # 1,5 -> 1.5
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    try:
        if re.fullmatch(r"-?\d+/\d+", s):
            n, d = s.split("/")
            val = int(n) / int(d)
        else:
            val = float(s)
    except (ValueError, ZeroDivisionError):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def numeric_correct(question, raw):
    val = parse_number(raw)
    if val is None or question.answer_min is None:
        return False
    lo, hi = question.answer_min, question.answer_max
    cfg = current_app.config
    tol = max(cfg["NUMERIC_ABS_TOLERANCE"], cfg["NUMERIC_REL_TOLERANCE"] * max(abs(lo), abs(hi)))
    return lo - tol <= val <= hi + tol


def evaluate(item):
    """True/False for an answered item, None if unanswered. Uses stable option ids."""
    q = item.question
    if not item.answered:
        return None
    if q.qtype == "numeric":
        return numeric_correct(q, item.numeric_answer)
    correct = {o.id for o in q.options if o.is_correct}
    chosen = set(item.selected or [])
    if q.qtype == "single":
        return len(chosen) == 1 and chosen == correct
    return chosen == correct  # multiple: all and only the correct ones


# ------------------------------------------------------------------ sessions
def select_questions(upload, assignment_ids=None, question_ids=None, random_count=None, shuffle_questions=False):
    pool = []
    wanted_a = set(assignment_ids or [])
    for a in upload.assignments:
        if wanted_a and a.id not in wanted_a:
            continue
        pool.extend(q for q in a.questions if q.playable)
    if question_ids:
        wanted = set(question_ids)
        pool = [q for q in pool if q.id in wanted]
    if random_count:
        random_count = max(1, min(int(random_count), len(pool)))
        pool = _rng.sample(pool, random_count) if pool else []
        if not shuffle_questions:
            order = {q.id: i for i, q in enumerate(q for a in upload.assignments for q in a.questions)}
            pool.sort(key=lambda q: order[q.id])
    if shuffle_questions:
        fisher_yates(pool)
    return pool


def create_session(owner, upload, questions, mode, title, time_limit=None, source="custom", config=None):
    if not questions:
        raise ApiError("No questions are ready to practise in this selection. "
                       "Questions without an answer must be fixed or excluded on the review page first.",
                       422, "no_questions")
    if mode not in ("practice", "exam"):
        raise ApiError("Mode must be 'practice' or 'exam'", 400, "bad_mode")
    s = QuizSession(owner_id=owner, upload_id=upload.id, mode=mode, title=title[:300], source=source,
                    config=config or {}, time_limit=time_limit if mode == "exam" and time_limit else None)
    db.session.add(s)
    db.session.flush()
    for pos, q in enumerate(questions):
        db.session.add(QuizItem(session_id=s.id, question_id=q.id, position=pos,
                                option_order=shuffled_option_ids(q)))
    db.session.commit()
    return s


def time_remaining(s):
    if not s.time_limit or s.status != "active":
        return None
    left = s.time_limit - (now() - s.created_at).total_seconds()
    return max(0, int(left))


def enforce_timer(s):
    """Exams auto-submit when time is up, even if the browser was closed."""
    if s.status == "active" and s.time_limit and time_remaining(s) == 0:
        submit(s, auto=True)


def reveal_allowed(s, item):
    if s.status == "submitted":
        return True
    return s.mode == "practice" and item.checked


# ------------------------------------------------------------------ payloads
def asset_url(asset_id):
    return f"/api/assets/{asset_id}"


def public_item(s, item, bookmarked_ids=frozenset()):
    """Question as the quiz screen sees it. No answer key unless reveal_allowed()."""
    q = item.question
    by_id = {o.id: o for o in q.options}
    order = [oid for oid in item.option_order if oid in by_id]
    order += [o.id for o in q.options if o.id not in order]  # options added later in review
    display = {by_id[oid].label: chr(65 + i) for i, oid in enumerate(order)}
    options = []
    for i, oid in enumerate(order):
        o = by_id[oid]
        text = render_reference(o.ref_template, o.ref_labels, display) if o.ref_template and o.ref_labels else o.text
        options.append({"id": o.id, "label": chr(65 + i), "text": text})
    data = {
        "position": item.position,
        "question_id": q.id,
        "assignment": q.assignment.name,
        "number": q.number,
        "type": q.qtype,
        "text": q.text,
        "figures": [{"url": asset_url(a.id), "width": a.width} for a in q.assets if a.kind == "question_figure"],
        "options": options,
        "selected": item.selected or [],
        "numeric_answer": item.numeric_answer or "",
        "answered": item.answered,
        "marked": item.marked,
        "visited": item.visited,
        "checked": item.checked,
        "bookmarked": q.id in bookmarked_ids,
        "feedback": None,
    }
    if reveal_allowed(s, item):
        correct_ids = [oid for oid in order if by_id[oid].is_correct]
        fb = {
            "is_correct": item.is_correct if item.checked or s.status == "submitted" else None,
            "correct_option_ids": correct_ids,
            "correct_labels": [chr(65 + order.index(oid)) for oid in correct_ids],
            "explanation": q.explanation,
            "explanation_figures": [{"url": asset_url(a.id), "width": a.width}
                                    for a in q.assets if a.kind == "explanation_figure"],
        }
        if q.qtype == "numeric":
            fb["correct_value"] = q.answer_value
            fb["correct_range"] = [q.answer_min, q.answer_max] if q.answer_min != q.answer_max else None
        data["feedback"] = fb
    return data


def item_flags(item):
    return {"position": item.position, "answered": item.answered, "marked": item.marked,
            "visited": item.visited, "checked": item.checked,
            "is_correct": item.is_correct if item.checked else None}


def session_state(s, owner):
    enforce_timer(s)
    bookmarked = {b.question_id for b in Bookmark.query.filter_by(owner_id=owner).all()}
    return {
        "id": s.id, "mode": s.mode, "title": s.title, "status": s.status, "upload_id": s.upload_id,
        "time_limit": s.time_limit, "time_remaining": time_remaining(s),
        "created_at": s.created_at.isoformat() + "Z",
        "items": [public_item(s, it, bookmarked) for it in s.items],
    }


# ------------------------------------------------------------------ answering
def get_item(s, position):
    for it in s.items:
        if it.position == position:
            return it
    raise ApiError("Question not found in this session", 404, "not_found")


def ensure_active(s):
    enforce_timer(s)
    if s.status != "active":
        raise ApiError("This session has already been submitted", 409, "submitted")


def save_answer(s, item, payload):
    ensure_active(s)
    if s.mode == "practice" and item.checked:
        raise ApiError("This answer was already checked. Start a new attempt to try again.", 409, "locked")
    q = item.question
    if q.qtype == "numeric":
        raw = str(payload.get("value", "")).strip()[:64]
        if raw and parse_number(raw) is None:
            raise ApiError("Please enter a number, for example 12, 0.5, -3 or 1e-3", 422, "not_a_number")
        item.numeric_answer = raw or None
        item.selected = None
    else:
        ids = payload.get("option_ids", [])
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise ApiError("option_ids must be a list of option ids", 400, "bad_option_ids")
        valid = {o.id for o in q.options}
        if any(i not in valid for i in ids):
            raise ApiError("Unknown option for this question", 400, "bad_option_ids")
        ids = list(dict.fromkeys(ids))
        if q.qtype == "single" and len(ids) > 1:
            raise ApiError("Only one option can be selected for this question", 422, "single_only")
        item.selected = ids or None
        item.numeric_answer = None
    item.visited = True
    item.answered_at = now() if item.answered else None
    db.session.commit()


def clear_answer(s, item):
    ensure_active(s)
    if s.mode == "practice" and item.checked:
        raise ApiError("A checked answer can't be cleared. Start a new attempt to try again.", 409, "locked")
    item.selected, item.numeric_answer, item.answered_at = None, None, None
    db.session.commit()


def check_answer(s, item):
    """Practice mode: evaluate one question now and lock it (one check per question per
    attempt, so the answer key can't be found by trying every option)."""
    ensure_active(s)
    if s.mode != "practice":
        raise ApiError("Answers are only shown after you submit the exam", 403, "exam_mode")
    if item.checked:
        return
    if not item.answered:
        raise ApiError("Choose an answer first", 422, "no_answer")
    item.is_correct = evaluate(item)
    item.checked = True
    db.session.commit()


def submit(s, auto=False):
    if s.status == "submitted":
        return s.results
    for it in s.items:
        if not it.checked:
            it.is_correct = evaluate(it)
            it.checked = it.answered
    s.status, s.submitted_at, s.auto_submitted = "submitted", now(), auto
    s.results = compute_results(s)
    db.session.commit()
    return s.results


# ------------------------------------------------------------------ results
def compute_results(s):
    items = list(s.items)
    total = len(items)
    attempted = sum(1 for i in items if i.answered)
    correct = sum(1 for i in items if i.answered and i.is_correct)
    incorrect = attempted - correct
    end = s.submitted_at or now()
    taken = int((end - s.created_at).total_seconds())
    if s.time_limit:
        taken = min(taken, s.time_limit)
    per = {}
    for i in items:
        a = i.question.assignment
        d = per.setdefault(a.id, {"assignment_id": a.id, "name": a.name, "total": 0, "attempted": 0,
                                  "correct": 0, "position": a.position})
        d["total"] += 1
        d["attempted"] += 1 if i.answered else 0
        d["correct"] += 1 if i.answered and i.is_correct else 0
    for d in per.values():
        d["incorrect"] = d["attempted"] - d["correct"]
        d["accuracy"] = round(100 * d["correct"] / d["attempted"], 2) if d["attempted"] else None
        d["score"] = round(100 * d["correct"] / d["total"], 2) if d["total"] else 0
    by_type = {}
    for i in items:
        t = i.question.qtype
        d = by_type.setdefault(t, {"total": 0, "correct": 0})
        d["total"] += 1
        d["correct"] += 1 if i.answered and i.is_correct else 0
    return {
        "total": total, "attempted": attempted, "correct": correct, "incorrect": incorrect,
        "unanswered": total - attempted,
        # accuracy = correct out of the questions you attempted; score = correct out of all questions
        "accuracy": round(100 * correct / attempted, 2) if attempted else None,
        "score": round(100 * correct / total, 2) if total else 0,
        "time_taken": taken, "time_limit": s.time_limit, "auto_submitted": s.auto_submitted,
        "assignments": sorted(per.values(), key=lambda d: d["position"]),
        "by_type": by_type,
        "items": [{"position": i.position, "question_id": i.question_id, "number": i.question.number,
                   "assignment": i.question.assignment.name, "answered": i.answered,
                   "is_correct": bool(i.is_correct) if i.answered else None, "marked": i.marked}
                  for i in items],
    }


def retry_session(owner, s, which="all"):
    """New attempt from a finished one. Option orders are re-shuffled.
    which: all / incorrect / unanswered / incorrect_unanswered / marked"""
    pick = {
        "all": lambda i: True,
        "incorrect": lambda i: i.answered and not i.is_correct,
        "unanswered": lambda i: not i.answered,
        "incorrect_unanswered": lambda i: not i.is_correct,
        "marked": lambda i: i.marked,
    }.get(which)
    if pick is None:
        raise ApiError("Unknown retry option", 400, "bad_retry")
    if s.status != "submitted" and which != "all":
        raise ApiError("Finish this attempt first", 409, "not_submitted")
    qs = [i.question for i in s.items if pick(i) and i.question.playable]
    if not qs:
        raise ApiError("There are no questions in that group to practise", 422, "no_questions")
    label = {"all": "Retry", "incorrect": "Incorrect answers", "unanswered": "Unanswered questions",
             "incorrect_unanswered": "Incorrect and unanswered", "marked": "Marked questions"}[which]
    base = re.sub(r"^(Retry|Incorrect answers|Unanswered questions|Incorrect and unanswered|Marked questions): ",
                  "", s.title)
    upload = s_upload(s)
    return create_session(owner, upload, qs, s.mode, f"{label}: {base}", s.time_limit,
                          source=f"retry_{which}", config=s.config)


def s_upload(s):
    from ..models import UploadSession
    return db.session.get(UploadSession, s.upload_id)


def bookmark_questions(owner, upload):
    ids = {b.question_id for b in Bookmark.query.filter_by(owner_id=owner).all()}
    return [q for a in upload.assignments for q in a.questions if q.id in ids and q.playable]


def history(owner, upload_id=None, limit=50):
    q = QuizSession.query.filter_by(owner_id=owner)
    if upload_id:
        q = q.filter_by(upload_id=upload_id)
    out = []
    for s in q.order_by(QuizSession.created_at.desc()).limit(limit).all():
        enforce_timer(s)
        r = s.results or {}
        out.append({"id": s.id, "title": s.title, "mode": s.mode, "status": s.status, "upload_id": s.upload_id,
                    "created_at": s.created_at.isoformat() + "Z", "total": len(s.items),
                    "answered": sum(1 for i in s.items if i.answered),
                    "correct": r.get("correct"), "accuracy": r.get("accuracy"), "score": r.get("score"),
                    "time_taken": r.get("time_taken"), "assignment_ids": (s.config or {}).get("assignment_ids")})
    return out


def last_attempts_by_assignment(owner, upload):
    """Latest finished single-assignment attempt per assignment, for the dashboard."""
    out = {}
    sessions = QuizSession.query.filter_by(owner_id=owner, upload_id=upload.id, status="submitted") \
        .order_by(QuizSession.submitted_at.desc()).all()
    for s in sessions:
        ids = (s.config or {}).get("assignment_ids") or []
        if len(ids) == 1 and ids[0] not in out and s.results:
            out[ids[0]] = {"session_id": s.id, "mode": s.mode, "score": s.results.get("score"),
                           "accuracy": s.results.get("accuracy"), "correct": s.results.get("correct"),
                           "total": s.results.get("total"),
                           "when": s.submitted_at.isoformat() + "Z"}
    return out

