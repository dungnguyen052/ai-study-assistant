from datetime import datetime
from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import new_id, utc_now


class QuizSet(Base):
    __tablename__ = 'quiz_sets'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[str | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'), index=True)
    title: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class QuizQuestion(Base):
    __tablename__ = 'quiz_questions'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    quiz_id: Mapped[str] = mapped_column(ForeignKey('quiz_sets.id', ondelete='CASCADE'), index=True)
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[list[dict[str, str]]] = mapped_column(JSON)
    correct_option_id: Mapped[str] = mapped_column(String(36))
    explanation: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PracticeAttempt(Base):
    __tablename__ = 'practice_attempts'
    __table_args__ = (
        Index('ix_practice_attempts_owner_submitted', 'owner_id', 'submitted_at', 'id'),
        CheckConstraint('question_count BETWEEN 1 AND 100', name='ck_practice_attempt_question_count'),
        CheckConstraint(
            '(submitted_at IS NULL AND answers IS NULL AND correct_count IS NULL AND blank_count IS NULL AND score IS NULL) OR '
            '(submitted_at IS NOT NULL AND answers IS NOT NULL AND correct_count IS NOT NULL AND blank_count IS NOT NULL AND '
            'score IS NOT NULL AND correct_count >= 0 AND blank_count >= 0 AND correct_count + blank_count <= question_count '
            'AND score BETWEEN 0 AND 100)',
            name='ck_practice_attempt_submission',
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    quiz_id: Mapped[str | None] = mapped_column(ForeignKey('quiz_sets.id', ondelete='SET NULL'), index=True)
    source_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey('practice_attempts.id', name='fk_practice_attempts_source_attempt_id', ondelete='SET NULL'), index=True,
    )
    quiz_title: Mapped[str] = mapped_column(String(160))
    # Course metadata belongs to the snapshot and survives course deletion.
    course_id: Mapped[str | None] = mapped_column(String(36))
    course_title: Mapped[str | None] = mapped_column(String(120))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    questions: Mapped[list[dict]] = mapped_column(JSON)
    answers: Mapped[dict[str, str] | None] = mapped_column(JSON(none_as_null=True))
    question_count: Mapped[int]
    correct_count: Mapped[int | None]
    blank_count: Mapped[int | None]
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
