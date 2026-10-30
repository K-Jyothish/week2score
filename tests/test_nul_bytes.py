"""PostgreSQL rejects NUL (0x00) characters in text and JSON. Some PDFs contain
them, which made whole uploads fail in production; they must be stripped on save."""
from app.extensions import db
from app.models import Assignment, Option, Question, UploadSession, strip_nul

from . import pdf_factory as pf


def test_strip_nul_nested():
    assert strip_nul("a\x00b") == "ab"
    assert strip_nul(["x\x00", {"k\x00": "v\x00"}]) == ["x", {"k": "v"}]
    assert strip_nul(5) == 5


def test_nul_removed_before_saving(app):
    with app.app_context():
        up = UploadSession(owner_id="o", title="Course\x00 name", message="m\x00")
        db.session.add(up)
        db.session.flush()
        a = Assignment(upload_id=up.id, position=0, name="Week\x00 1", source_filename="w\x001.pdf", pages=1,
                       warnings=["odd\x00 char"])
        db.session.add(a)
        db.session.flush()
        q = Question(assignment_id=a.id, position=0, number=1, qtype="single", text="What\x00 is 2+2?",
                     explanation="Because\x00", warnings=[{"msg": "x\x00"}])
        db.session.add(q)
        db.session.flush()
        db.session.add(Option(question_id=q.id, position=0, label="A", text="4\x00", is_correct=True))
        db.session.commit()
        db.session.expire_all()
        assert up.title == "Course name" and up.message == "m"
        assert a.name == "Week 1" and a.warnings == ["odd char"]
        assert q.text == "What is 2+2?" and q.explanation == "Because" and q.warnings == [{"msg": "x"}]
        assert q.options[0].text == "4"
        # edits go through the same path
        q.text = "Edited\x00"
        db.session.commit()
        db.session.expire_all()
        assert q.text == "Edited"


def test_upload_with_nul_in_pdf_text(client):
    data = pf.nptel_style("Course\x00 X: Assignment 1")
    res = client.upload([("a1.pdf", data)])
    assert res.status_code in (200, 201, 202), res.get_json()
