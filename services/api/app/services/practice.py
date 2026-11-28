from decimal import Decimal

from sqlalchemy import select

from app.models import PracticeAttempt


def submitted_attempt_summaries(owner_id: str):
    return select(
        PracticeAttempt.id, PracticeAttempt.quiz_id, PracticeAttempt.source_attempt_id, PracticeAttempt.quiz_title,
        PracticeAttempt.course_id, PracticeAttempt.course_title, PracticeAttempt.started_at, PracticeAttempt.submitted_at,
        PracticeAttempt.correct_count, PracticeAttempt.blank_count, PracticeAttempt.question_count, PracticeAttempt.score,
    ).where(PracticeAttempt.owner_id == owner_id, PracticeAttempt.submitted_at.is_not(None))


def score_percent(correct_count: int, question_count: int) -> Decimal:
    return (Decimal(correct_count * 100) / question_count).quantize(Decimal('0.01'))
