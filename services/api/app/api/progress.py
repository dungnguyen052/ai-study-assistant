from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import and_, case, func, select, true
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import Course, PracticeAttempt, User
from app.schemas.practice import AttemptSummary
from app.schemas.progress import CourseProgress, PracticeMetrics, ProgressRead
from app.services.practice import score_percent, submitted_attempt_summaries

router = APIRouter(tags=['progress'])


def metrics(count: int, review_count: int, correct_count: int, question_count: int) -> PracticeMetrics:
    return PracticeMetrics(attempt_count=count, original_count=count - review_count, review_count=review_count,
                           correct_count=correct_count, question_count=question_count,
                           accuracy=float(score_percent(correct_count, question_count)) if question_count else None)


def course_progress(db: Session, owner_id: str, limit: int, offset: int) -> tuple[list[CourseProgress], bool]:
    # Rank historical snapshots within a course so renames never create a second group.
    ranked = select(
        PracticeAttempt.course_id, PracticeAttempt.course_title, PracticeAttempt.source_attempt_id,
        PracticeAttempt.correct_count, PracticeAttempt.question_count, PracticeAttempt.submitted_at,
        func.row_number().over(partition_by=PracticeAttempt.course_id,
                               order_by=(PracticeAttempt.submitted_at.desc(), PracticeAttempt.id.desc())).label('rank'),
    ).where(PracticeAttempt.owner_id == owner_id, PracticeAttempt.submitted_at.is_not(None)).subquery()
    latest = func.max(ranked.c.submitted_at).label('latest_submitted_at')
    grouped = select(
        ranked.c.course_id, func.max(case((ranked.c.rank == 1, ranked.c.course_title))).label('course_title'),
        func.count().label('attempt_count'), func.count(ranked.c.source_attempt_id).label('review_count'),
        func.sum(ranked.c.correct_count).label('correct_count'), func.sum(ranked.c.question_count).label('question_count'), latest,
    ).group_by(ranked.c.course_id).order_by(latest.desc(), ranked.c.course_id.asc().nulls_last()).offset(offset).limit(limit + 1).subquery()
    rows = db.execute(select(grouped, Course.id.is_not(None).label('course_exists'),
                             func.coalesce(Course.title, grouped.c.course_title).label('display_title'))
                      .outerjoin(Course, and_(Course.id == grouped.c.course_id, Course.owner_id == owner_id))
                      .order_by(grouped.c.latest_submitted_at.desc(), grouped.c.course_id.asc().nulls_last())).all()
    groups = [CourseProgress(
        **metrics(row.attempt_count, row.review_count, row.correct_count, row.question_count).model_dump(),
        course_id=row.course_id, course_title=row.display_title, course_exists=row.course_exists,
        latest_submitted_at=row.latest_submitted_at,
    ) for row in rows[:limit]]
    return groups, len(rows) > limit


@router.get('/progress', response_model=ProgressRead)
def get_progress(
    response: Response, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
    recent_limit: Annotated[int, Query(ge=1, le=20)] = 5,
    course_limit: Annotated[int, Query(ge=1, le=100)] = 20,
    course_offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
):
    response.headers['Cache-Control'] = 'no-store'
    totals = select(
        func.count().label('attempt_count'), func.count(PracticeAttempt.source_attempt_id).label('review_count'),
        func.coalesce(func.sum(PracticeAttempt.correct_count), 0).label('total_correct'),
        func.coalesce(func.sum(PracticeAttempt.question_count), 0).label('total_questions'),
    ).where(PracticeAttempt.owner_id == user.id, PracticeAttempt.submitted_at.is_not(None)).subquery()
    recent = submitted_attempt_summaries(user.id).order_by(PracticeAttempt.submitted_at.desc(), PracticeAttempt.id.desc())
    recent = recent.limit(recent_limit).subquery()
    # Totals and newest attempts share one read, including when there are zero results.
    rows = db.execute(select(totals, recent).select_from(totals.outerjoin(recent, true()))
                      .order_by(recent.c.submitted_at.desc(), recent.c.id.desc())).mappings().all()
    overall = rows[0]
    results = [AttemptSummary.model_validate(row) for row in rows if row['id'] is not None]
    courses, has_more = course_progress(db, user.id, course_limit, course_offset)
    return ProgressRead(
        **metrics(overall['attempt_count'], overall['review_count'], overall['total_correct'], overall['total_questions']).model_dump(),
        latest_attempt=results[0] if results else None, recent_attempts=results, courses=courses, has_more_courses=has_more,
    )
