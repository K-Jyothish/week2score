"""Extraction verification: what the uploader sees and edits before practising.

This is the only place (besides quiz feedback) that returns answer keys, and only
to the owner of the upload - it is their own material, shown so they can check it.
"""
from __future__ import annotations

from ..extensions import db
from ..models import Asset, Option
from ..processing.pipeline import MISSING_ANSWER, NEEDS_REVIEW, UNSUPPORTED, VERIFIED
from ..processing.references import analyse_question
from ..security import ApiError
from .quiz import asset_url, parse_number

TYPES = ("single", "multiple", "numeric")


def effective_status(q):
    """Status after the uploader's edits/approval."""
    if q.excluded:
        return "excluded"
    if not q.has_answer:
        return MISSING_ANSWER if q.status != UNSUPPORTED or q.text else UNSUPPORTED
    if q.qtype in ("single", "multiple") and len(q.options) < 2:
        return NEEDS_REVIEW
    if q.approved or q.edited:
        return VERIFIED
    return q.status if q.status in (VERIFIED, NEEDS_REVIEW) else NEEDS_REVIEW


def assignment_summary(a):
    counts = {}
    for q in a.questions:
        st = effective_status(q)
        counts[st] = counts.get(st, 0) + 1
    playable = sum(1 for q in a.questions if q.playable)
    unresolved = counts.get(MISSING_ANSWER, 0) + counts.get(UNSUPPORTED, 0)
    if not a.questions:
        status = "failed"
    elif unresolved:
        status = "action_needed"
    elif counts.get(NEEDS_REVIEW):
        status = "needs_review"
    else:
        status = "ready"
    return {"id": a.id, "name": a.name, "source_filename": a.source_filename, "pages": a.pages,
            "question_count": len(a.questions), "playable_count": playable, "status": status,
            "status_counts": counts, "warnings": a.warnings or []}


def review_question(q):
    return {
        "id": q.id, "number": q.number, "position": q.position, "type": q.qtype, "text": q.text,
        "explanation": q.explanation or "", "status": effective_status(q), "extracted_status": q.status,
        "warnings": q.warnings or [], "excluded": q.excluded, "approved": q.approved, "edited": q.edited,
        "shuffle_mode": q.shuffle_mode, "source_page": q.source_page, "answer_source": q.answer_source,
        "options": [{"id": o.id, "label": o.label, "text": o.text, "is_correct": o.is_correct,
                     "pinned": o.pinned} for o in q.options],
        "numeric": {"value": q.answer_value, "min": q.answer_min, "max": q.answer_max},
        "figures": [{"id": a.id, "url": asset_url(a.id), "kind": a.kind, "width": a.width} for a in q.assets],
        "playable": q.playable,
    }


def review_assignment(a):
    pages = Asset.query.filter_by(assignment_id=a.id, kind="page").order_by(Asset.page).all()
    data = assignment_summary(a)
    data["pages"] = [{"page": p.page, "url": asset_url(p.id)} for p in pages]
    data["questions"] = [review_question(q) for q in a.questions]
    return data


def _num(v, field):
    if v in (None, ""):
        return None
    n = parse_number(v)
    if n is None:
        raise ApiError(f"{field} must be a number", 422, "bad_number")
    return n


def update_question(q, data):
    """Apply edits from the review screen. Every field is optional."""
    changed = False
    if "text" in data:
        q.text = str(data["text"])[:20000]
        changed = True
    if "explanation" in data:
        q.explanation = (str(data["explanation"])[:20000].strip() or None)
        changed = True
    if "type" in data:
        if data["type"] not in TYPES:
            raise ApiError("Type must be single, multiple or numeric", 422, "bad_type")
        q.qtype = data["type"]
        changed = True
    if "options" in data:
        opts = data["options"]
        if not isinstance(opts, list) or len(opts) > 12:
            raise ApiError("options must be a list (at most 12)", 422, "bad_options")
        existing = {o.id: o for o in q.options}
        keep = []
        for pos, od in enumerate(opts):
            if not isinstance(od, dict):
                raise ApiError("Each option must be an object", 422, "bad_options")
            text = str(od.get("text", "")).strip()[:5000]
            if not text:
                continue  # empty option = removed
            o = existing.get(od.get("id")) if od.get("id") is not None else None
            if o is None:
                o = Option(question_id=q.id, label=chr(65 + pos), position=pos)
                db.session.add(o)
                q.options.append(o)
            o.text, o.position = text, pos
            o.label = chr(65 + pos)
            o.is_correct = bool(od.get("is_correct"))
            keep.append(o)
        for oid, o in existing.items():
            if o not in keep:
                q.options.remove(o)
                db.session.delete(o)
        # re-detect "All of the above" / "Both A and C" after edits
        info, mode, _ = analyse_question([{"label": o.label, "text": o.text} for o in keep], q.text)
        for o, i in zip(keep, info):
            o.pinned, o.ref_labels, o.ref_template = i["pinned"], i["ref_labels"], i["ref_template"]
        if data.get("shuffle_mode") is None:
            q.shuffle_mode = mode
        changed = True
    if "numeric" in data and isinstance(data["numeric"], dict):
        n = data["numeric"]
        val, lo, hi = _num(n.get("value"), "Value"), _num(n.get("min"), "Minimum"), _num(n.get("max"), "Maximum")
        if val is not None and lo is None and hi is None:
            lo = hi = val
        if lo is not None and hi is None:
            hi = lo
        if hi is not None and lo is None:
            lo = hi
        if lo is not None and hi is not None and lo > hi:
            lo, hi = hi, lo
        q.answer_value = val if val is not None else lo
        q.answer_min, q.answer_max = lo, hi
        changed = True
    if "shuffle_mode" in data:
        if data["shuffle_mode"] not in ("shuffle", "keep"):
            raise ApiError("shuffle_mode must be shuffle or keep", 422, "bad_shuffle")
        q.shuffle_mode = data["shuffle_mode"]
    if "excluded" in data:
        q.excluded = bool(data["excluded"])
    if "approved" in data:
        q.approved = bool(data["approved"])
    if changed:
        q.edited = True
        q.answer_source = q.answer_source or "edited"
    # validate the answer key for the chosen type
    if q.qtype == "single" and sum(1 for o in q.options if o.is_correct) > 1:
        raise ApiError("A single-correct question can have only one correct option. "
                       "Change the type to multiple-correct or untick the extra options.", 422, "too_many_correct")
    db.session.commit()
    return q


def reorder(assignment, ids):
    by_id = {q.id: q for q in assignment.questions}
    if sorted(ids) != sorted(by_id):
        raise ApiError("question_ids must list every question in this assignment exactly once", 422, "bad_order")
    for pos, qid in enumerate(ids):
        by_id[qid].position = pos
    db.session.commit()


def approve_all(upload):
    n = 0
    for a in upload.assignments:
        for q in a.questions:
            if not q.excluded and q.has_answer and not q.approved:
                q.approved = True
                n += 1
    db.session.commit()
    return n

