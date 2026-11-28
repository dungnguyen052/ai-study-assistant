"""Đáp án đối chiếu cho chế độ luyện tập của Tutor: lấy từ câu hỏi Practice của chính người dùng.

Mô hình chỉ được tạo lại các phương án cho một câu đã có đáp án và lời giải. Không tìm thấy, thiếu lời giải
hoặc nhiều câu trùng đề nhưng khác đáp án thì trả None để Tutor báo "chưa kiểm chứng".
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import QuizQuestion, QuizSet, User
from app.services.tutor_engine import PracticeOracle, TutorRequest, normalized

MAX_CANDIDATES = 50


def resolve_practice_oracle(db: Session, user: User, request: TutorRequest) -> PracticeOracle | None:
    if request.mode != 'practice':
        return None
    query = (select(QuizQuestion).join(QuizSet, QuizSet.id == QuizQuestion.quiz_id)
             .where(QuizSet.owner_id == user.id))
    if request.course_id is not None:
        query = query.where(QuizSet.course_id == request.course_id)
    wanted = normalized(request.question)
    found = {}
    for question in db.scalars(query.order_by(QuizQuestion.created_at.desc(), QuizQuestion.id).limit(5000)):
        if normalized(question.prompt) != wanted or not (question.explanation or '').strip():
            continue
        answer = next((option.get('text') for option in question.options or []
                       if isinstance(option, dict) and option.get('id') == question.correct_option_id), None)
        if not isinstance(answer, str) or not answer.strip():
            continue
        found[(normalized(answer), normalized(question.explanation))] = PracticeOracle(
            question.prompt, answer, question.explanation)
        if len(found) > MAX_CANDIDATES:
            break
    return next(iter(found.values())) if len(found) == 1 else None
