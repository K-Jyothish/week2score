"""Run the whole engine for one upload (notebook cell 5, made reusable).

Produces plain Python data; ``app.services.processing`` stores it in the
database. Nothing here touches Flask, so it can run in a worker thread or a CLI.
"""
from __future__ import annotations

import os

from .archive import Limits, open_pdf
from .parser import parse_document
from .references import analyse_question

PAGE_PREVIEW_DPI = 110

# Review statuses shown to the uploader
VERIFIED = "verified"
NEEDS_REVIEW = "needs_review"
MISSING_ANSWER = "missing_answer"
UNSUPPORTED = "unsupported"
FAILED = "failed"


def question_status(q):
    """Status for one extracted question (see the verification screen)."""
    if q["type"] == "unknown" or q["answer"] in (None, [], {}):
        if not q["options"] and not q["question"]:
            return UNSUPPORTED
        return MISSING_ANSWER
    if q["warnings"]:
        return NEEDS_REVIEW
    return VERIFIED


def page_previews(doc, dpi=PAGE_PREVIEW_DPI):
    """PNG of every page, for side-by-side comparison in the review screen."""
    out = []
    for pno, page in enumerate(doc, 1):
        pix = page.get_pixmap(dpi=dpi)
        out.append({"page": pno, "png": pix.tobytes("png"), "width": round(page.rect.width, 1)})
    return out


def process_pdf(display_name, path, limits: Limits):
    """Parse one PDF. Always returns a document dict; failures are reported, not raised."""
    base = {"filename": os.path.basename(display_name), "path_in_upload": display_name,
            "pages": 0, "questions": [], "warnings": [], "previews": [], "name": None, "course": None}
    doc, problem = open_pdf(path, limits)
    if doc is None:
        return dict(base, status=FAILED, message=problem)
    try:
        base["pages"] = doc.page_count
        parsed = parse_document(doc, display_name)
        base.update(name=parsed["name"], course=parsed["course"], warnings=parsed["warnings"])
        if parsed.get("unsupported"):
            base["previews"] = page_previews(doc)
            return dict(base, status=UNSUPPORTED, message=parsed["warnings"][0])
        for q in parsed["questions"]:
            info, mode, warn = analyse_question(q["options"], q["question"])
            for o, i in zip(q["options"], info):
                o.update(pinned=i["pinned"], ref_labels=i["ref_labels"], ref_template=i["ref_template"])
            q["shuffle_mode"] = mode
            if warn:
                q["warnings"].append(warn)
            q["status"] = question_status(q)
        base["questions"] = parsed["questions"]
        base["previews"] = page_previews(doc)
        if not parsed["questions"]:
            return dict(base, status=UNSUPPORTED, message="No numbered questions were found in this PDF")
        return dict(base, status="ok", message=None)
    except Exception as e:  # one bad PDF must not stop the rest of the upload
        return dict(base, status=FAILED, message=f"extraction failed ({type(e).__name__})")
    finally:
        doc.close()
