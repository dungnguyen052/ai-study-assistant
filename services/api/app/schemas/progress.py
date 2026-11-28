from pydantic import BaseModel

from app.schemas.practice import AttemptSummary, UtcTimestamp


class PracticeMetrics(BaseModel):
    attempt_count: int
    original_count: int
    review_count: int
    correct_count: int
    question_count: int
    accuracy: float | None


class CourseProgress(PracticeMetrics):
    course_id: str | None
    course_title: str | None
    course_exists: bool
    latest_submitted_at: UtcTimestamp


class ProgressRead(PracticeMetrics):
    latest_attempt: AttemptSummary | None
    recent_attempts: list[AttemptSummary]
    courses: list[CourseProgress]
    has_more_courses: bool
