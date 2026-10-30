"""Database models.

Ownership: every upload, quiz and bookmark belongs to an ``owner_id`` - a random
anonymous token kept in the visitor's signed session cookie. Every query in the
API filters by it, so visitors can never see each other's data. A future
``User`` table can claim owner ids to add accounts and cross-device history.

Answer keys live only in ``Option.is_correct`` and the ``Question.answer_*``
columns. The public serializers in ``app.services.quiz`` never read them before
an answer is evaluated.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from .extensions import db


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id():
    return secrets.token_urlsafe(12)


class UploadSession(db.Model):
    __tablename__ = "upload_sessions"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200), default="My upload")
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued/processing/ready/failed
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    files = relationship("UploadedFile", back_populates="upload", cascade="all, delete-orphan",
                         order_by="UploadedFile.position")
    assignments = relationship("Assignment", back_populates="upload", cascade="all, delete-orphan",
                               order_by="Assignment.position")


class UploadedFile(db.Model):
    """One PDF found in the upload. The PDF itself is NOT stored after processing."""
    __tablename__ = "uploaded_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("upload_sessions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    filename: Mapped[str] = mapped_column(String(300))
    pages: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20))  # ok / failed / unsupported / skipped
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload = relationship("UploadSession", back_populates="files")


class Assignment(db.Model):
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("upload_sessions.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int | None] = mapped_column(ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    source_filename: Mapped[str] = mapped_column(String(300))
    pages: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    upload = relationship("UploadSession", back_populates="assignments")
    questions = relationship("Question", back_populates="assignment", cascade="all, delete-orphan",
                             order_by="Question.position")


class Question(db.Model):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    number: Mapped[int] = mapped_column(Integer)          # number printed in the PDF
    qtype: Mapped[str] = mapped_column(String(12))        # single / multiple / numeric / unknown
    text: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    # numeric answer key (secret)
    answer_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    answer_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    answer_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    answer_source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="verified")
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    approved: Mapped[bool] = mapped_column(Boolean, default=False)   # uploader reviewed it
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    shuffle_mode: Mapped[str] = mapped_column(String(10), default="shuffle")  # shuffle / keep
    source_page: Mapped[int] = mapped_column(Integer, default=1)

    assignment = relationship("Assignment", back_populates="questions")
    options = relationship("Option", back_populates="question", cascade="all, delete-orphan",
                           order_by="Option.position")
    assets = relationship("Asset", back_populates="question", cascade="all, delete-orphan",
                          order_by="Asset.position")

    @property
    def has_answer(self):
        if self.qtype == "numeric":
            return self.answer_min is not None and self.answer_max is not None
        if self.qtype == "single":
            return sum(1 for o in self.options if o.is_correct) == 1
        if self.qtype == "multiple":
            return sum(1 for o in self.options if o.is_correct) >= 1
        return False

    @property
    def playable(self):
        """Can go into a practice/exam session."""
        if self.excluded or not self.has_answer:
            return False
        if self.qtype in ("single", "multiple") and len(self.options) < 2:
            return False
        return True


class Option(db.Model):
    """An answer option. ``id`` is the stable internal option ID used for evaluation."""
    __tablename__ = "options"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)   # original order in the PDF
    label: Mapped[str] = mapped_column(String(4))    # original label in the PDF (A, B, ...)
    text: Mapped[str] = mapped_column(Text, default="")
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)  # secret
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)      # "All of the above" stays put
    ref_labels: Mapped[list | None] = mapped_column(JSON, nullable=True)  # ["A", "C"] for "Both A and C"
    ref_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    question = relationship("Question", back_populates="options")


class Asset(db.Model):
    """PNG images: question figures, explanation figures and page previews.
    Stored in the database so they survive redeploys on hosts without persistent disks."""
    __tablename__ = "assets"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=new_id)
    upload_id: Mapped[str] = mapped_column(ForeignKey("upload_sessions.id", ondelete="CASCADE"), index=True)
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"),
                                                      nullable=True, index=True)
    question_id: Mapped[int | None] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"),
                                                    nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(24))  # question_figure / explanation_figure / page
    page: Mapped[int] = mapped_column(Integer, default=1)
    position: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[float] = mapped_column(Float, default=0)  # PDF points, to show at true size
    mime: Mapped[str] = mapped_column(String(40), default="image/png")
    data: Mapped[bytes] = mapped_column(LargeBinary)
    question = relationship("Question", back_populates="assets")


class QuizSession(db.Model):
    """One practice or exam attempt. Option orders are fixed per attempt in QuizItem."""
    __tablename__ = "quiz_sessions"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("upload_sessions.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(10))  # practice / exam
    title: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(30), default="custom")
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # what was selected, to allow "retry"
    time_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)  # seconds
    status: Mapped[str] = mapped_column(String(12), default="active")  # active / submitted
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    auto_submitted: Mapped[bool] = mapped_column(Boolean, default=False)
    results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    items = relationship("QuizItem", back_populates="session", cascade="all, delete-orphan",
                         order_by="QuizItem.position")


class QuizItem(db.Model):
    """A question inside an attempt, with that attempt's option order and the user's answer."""
    __tablename__ = "quiz_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("quiz_sessions.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    option_order: Mapped[list] = mapped_column(JSON, default=list)  # option ids in display order
    selected: Mapped[list | None] = mapped_column(JSON, nullable=True)  # option ids
    numeric_answer: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visited: Mapped[bool] = mapped_column(Boolean, default=False)
    marked: Mapped[bool] = mapped_column(Boolean, default=False)
    checked: Mapped[bool] = mapped_column(Boolean, default=False)  # evaluated (practice: locked)
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    session = relationship("QuizSession", back_populates="items")
    question = relationship("Question")

    @property
    def answered(self):
        return bool(self.selected) or bool((self.numeric_answer or "").strip())


class Bookmark(db.Model):
    __tablename__ = "bookmarks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (db.UniqueConstraint("owner_id", "question_id", name="uq_bookmark"),)


# --- NUL characters -----------------------------------------------------------
# Some PDFs put NUL (0x00) characters in their text. SQLite stores them, but
# PostgreSQL rejects any text or JSON containing one, which made a whole upload
# fail in production. They are never meaningful, so strip them from every text
# and JSON value just before it is written.

def strip_nul(value):
    if isinstance(value, str):
        return value.replace("\x00", "") if "\x00" in value else value
    if isinstance(value, list):
        return [strip_nul(v) for v in value]
    if isinstance(value, dict):
        return {strip_nul(k): strip_nul(v) for k, v in value.items()}
    return value


@event.listens_for(Session, "before_flush")
def _strip_nul_before_flush(session, flush_context, instances):
    for obj in list(session.new) + list(session.dirty):
        for attr in sa_inspect(obj).mapper.column_attrs:
            value = getattr(obj, attr.key, None)
            if isinstance(value, (str, list, dict)):
                cleaned = strip_nul(value)
                if cleaned != value:
                    setattr(obj, attr.key, cleaned)
