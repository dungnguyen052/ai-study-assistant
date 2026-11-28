from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import Course, PracticeAttempt, QuizQuestion, QuizSet, User
from app.models.entities import new_id, utc_now
from app.schemas.practice import (
    MAX_QUESTIONS,
    AttemptPage,
    AttemptResult,
    AttemptStart,
    AttemptSubmit,
    AttemptSummary,
    Identifier,
    QuestionRead,
    QuestionWrite,
    QuizCreate,
    QuizDetail,
    QuizPage,
    QuizSummary,
    QuizUpdate,
    ResultQuestion,
)
from app.services.ownership import own_course
from app.services.practice import score_percent, submitted_attempt_summaries

router = APIRouter(prefix='/practice', tags=['practice'])
ActiveUser = Annotated[User, Depends(current_user)]
Database = Annotated[Session, Depends(get_db)]
PageLimit = Annotated[int, Query(ge=1, le=100)]
PageOffset = Annotated[int, Query(ge=0, le=2147483647)]


def own_quiz(db: Session, user: User, quiz_id: str, *, lock: bool = False) -> QuizSet:
    query = select(QuizSet).where(QuizSet.id == quiz_id, QuizSet.owner_id == user.id)
    if lock:
        query = query.with_for_update()
    quiz = db.scalar(query)
    if quiz is None:
        raise HTTPException(404, 'Không tìm thấy bộ câu hỏi')
    return quiz


def course_title(db: Session, quiz: QuizSet) -> str | None:
    if quiz.course_id is None:
        return None
    return db.scalar(select(Course.title).where(Course.id == quiz.course_id, Course.owner_id == quiz.owner_id))


def quiz_summary(quiz: QuizSet, title: str | None, question_count: int) -> QuizSummary:
    return QuizSummary(id=quiz.id, title=quiz.title, course_id=quiz.course_id if title is not None else None, course_title=title,
                       question_count=question_count, created_at=quiz.created_at, updated_at=quiz.updated_at)


def quiz_questions(db: Session, quiz: QuizSet):
    return db.scalars(select(QuizQuestion).where(QuizQuestion.quiz_id == quiz.id)
                      .order_by(QuizQuestion.created_at, QuizQuestion.id)).all()


def question_count(db: Session, quiz: QuizSet) -> int:
    return db.scalar(select(func.count(QuizQuestion.id)).where(QuizQuestion.quiz_id == quiz.id))


def quiz_question(db: Session, quiz: QuizSet, question_id: str) -> QuizQuestion:
    question = db.scalar(select(QuizQuestion).where(QuizQuestion.id == question_id, QuizQuestion.quiz_id == quiz.id))
    if question is None:
        raise HTTPException(404, 'Không tìm thấy câu hỏi')
    return question


def apply_question(question: QuizQuestion, data: QuestionWrite):
    options = [{'id': new_id(), 'text': choice} for choice in data.options]
    question.prompt = data.prompt
    question.options = options
    question.correct_option_id = options[data.correct_option_index]['id']
    question.explanation = data.explanation


@router.get('/quizzes', response_model=QuizPage)
def list_quizzes(response: Response, user: ActiveUser, db: Database, course_id: Identifier | None = None,
                 limit: PageLimit = 30, offset: PageOffset = 0):
    response.headers['Cache-Control'] = 'no-store'
    query = select(QuizSet, Course.title).outerjoin(Course, and_(Course.id == QuizSet.course_id, Course.owner_id == user.id))
    query = query.where(QuizSet.owner_id == user.id)
    if course_id is not None:
        own_course(db, user, course_id)
        query = query.where(QuizSet.course_id == course_id)
    rows = db.execute(query.order_by(QuizSet.created_at.desc(), QuizSet.id.desc()).offset(offset).limit(limit + 1)).all()
    page = rows[:limit]
    if not page:
        return QuizPage(items=[], has_more=False)
    counts = db.execute(select(QuizQuestion.quiz_id, func.count(QuizQuestion.id))
                        .where(QuizQuestion.quiz_id.in_([quiz.id for quiz, _ in page]))
                        .group_by(QuizQuestion.quiz_id)).all()
    counts_by_id = dict(counts)
    return QuizPage(items=[quiz_summary(quiz, title, counts_by_id.get(quiz.id, 0)) for quiz, title in page], has_more=len(rows) > limit)


@router.post('/quizzes', response_model=QuizSummary, status_code=201)
def create_quiz(data: QuizCreate, user: ActiveUser, db: Database):
    course = own_course(db, user, data.course_id, lock_reference=True)
    quiz = QuizSet(owner_id=user.id, **data.model_dump())
    db.add(quiz)
    db.flush()
    result = quiz_summary(quiz, course.title, 0)
    db.commit()
    return result


@router.get('/quizzes/{quiz_id}', response_model=QuizDetail)
def get_quiz(quiz_id: str, response: Response, user: ActiveUser, db: Database):
    response.headers['Cache-Control'] = 'no-store'
    quiz = own_quiz(db, user, quiz_id)
    questions = [QuestionRead.model_validate(question) for question in quiz_questions(db, quiz)]
    summary = quiz_summary(quiz, course_title(db, quiz), len(questions))
    return QuizDetail(**summary.model_dump(), questions=questions)


@router.patch('/quizzes/{quiz_id}', response_model=QuizSummary)
def update_quiz(quiz_id: str, data: QuizUpdate, user: ActiveUser, db: Database):
    if data.course_id is not None:
        # Course deletion locks the course before setting the quiz reference to null.
        own_course(db, user, data.course_id, lock_reference=True)
    quiz = own_quiz(db, user, quiz_id, lock=True)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(quiz, key, value)
    db.flush()
    result = quiz_summary(quiz, course_title(db, quiz), question_count(db, quiz))
    db.commit()
    return result


@router.delete('/quizzes/{quiz_id}', status_code=204)
def delete_quiz(quiz_id: str, user: ActiveUser, db: Database) -> None:
    db.delete(own_quiz(db, user, quiz_id, lock=True))
    db.commit()


@router.post('/quizzes/{quiz_id}/questions', response_model=QuestionRead, status_code=201)
def create_question(quiz_id: str, data: QuestionWrite, user: ActiveUser, db: Database):
    quiz = own_quiz(db, user, quiz_id, lock=True)
    if question_count(db, quiz) >= MAX_QUESTIONS:
        raise HTTPException(409, f'Mỗi bộ có tối đa {MAX_QUESTIONS} câu hỏi')
    question = QuizQuestion(quiz_id=quiz.id)
    apply_question(question, data)
    quiz.updated_at = utc_now()
    db.add(question)
    db.flush()
    result = QuestionRead.model_validate(question)
    db.commit()
    return result


@router.patch('/quizzes/{quiz_id}/questions/{question_id}', response_model=QuestionRead)
def update_question(quiz_id: str, question_id: str, data: QuestionWrite, user: ActiveUser, db: Database):
    quiz = own_quiz(db, user, quiz_id, lock=True)
    question = quiz_question(db, quiz, question_id)
    apply_question(question, data)
    quiz.updated_at = utc_now()
    db.flush()
    result = QuestionRead.model_validate(question)
    db.commit()
    return result


@router.delete('/quizzes/{quiz_id}/questions/{question_id}', status_code=204)
def delete_question(quiz_id: str, question_id: str, user: ActiveUser, db: Database) -> None:
    quiz = own_quiz(db, user, quiz_id, lock=True)
    db.delete(quiz_question(db, quiz, question_id))
    quiz.updated_at = utc_now()
    db.commit()


@router.post('/quizzes/{quiz_id}/attempts', response_model=AttemptStart, status_code=201)
def start_attempt(quiz_id: str, user: ActiveUser, db: Database):
    # Question writes take the same quiz lock so this snapshot has one consistent version.
    quiz = own_quiz(db, user, quiz_id, lock=True)
    questions = [QuestionRead.model_validate(question).model_dump() for question in quiz_questions(db, quiz)]
    if not questions:
        raise HTTPException(409, 'Hãy thêm câu hỏi trước khi bắt đầu luyện tập')
    title = course_title(db, quiz)
    attempt = PracticeAttempt(owner_id=user.id, quiz_id=quiz.id, quiz_title=quiz.title,
                              course_id=quiz.course_id if title is not None else None, course_title=title,
                              questions=questions, question_count=len(questions))
    return persist_attempt_start(db, attempt)


def persist_attempt_start(db: Session, attempt: PracticeAttempt) -> AttemptStart:
    db.add(attempt)
    db.flush()
    result = AttemptStart.model_validate(attempt)
    db.commit()
    return result


def own_attempt(db: Session, user: User, attempt_id: str) -> PracticeAttempt:
    attempt = db.scalar(select(PracticeAttempt).where(PracticeAttempt.id == attempt_id, PracticeAttempt.owner_id == user.id)
                        .execution_options(populate_existing=True))
    if attempt is None:
        raise HTTPException(404, 'Không tìm thấy lượt luyện tập')
    return attempt


@router.post('/attempts/{attempt_id}/review', response_model=AttemptStart, status_code=201)
def review_attempt(attempt_id: str, user: ActiveUser, db: Database):
    source = own_attempt(db, user, attempt_id)
    if source.submitted_at is None:
        raise HTTPException(409, 'Hãy nộp bài trước khi ôn lại các câu chưa đúng')
    answers = source.answers or {}
    questions = [question for question in source.questions if answers.get(question['id']) != question['correct_option_id']]
    if not questions:
        raise HTTPException(409, 'Bạn đã trả lời đúng tất cả câu hỏi trong lượt này')

    quiz_id = None
    if source.quiz_id is not None:
        # Keep the optional live quiz link only if the quiz still exists when the review is created.
        quiz_id = db.scalar(select(QuizSet.id).where(QuizSet.id == source.quiz_id, QuizSet.owner_id == user.id)
                            .with_for_update(read=True, key_share=True))
    attempt = PracticeAttempt(owner_id=user.id, source_attempt_id=source.id, quiz_id=quiz_id, quiz_title=source.quiz_title,
                              course_id=source.course_id, course_title=source.course_title,
                              questions=questions, question_count=len(questions))
    return persist_attempt_start(db, attempt)


def attempt_result(attempt: PracticeAttempt) -> AttemptResult:
    answers = attempt.answers or {}
    summary = AttemptSummary.model_validate(attempt)
    questions = []
    for question in attempt.questions:
        selected = answers.get(question['id'])
        questions.append(ResultQuestion(**question, selected_option_id=selected, is_correct=selected == question['correct_option_id']))
    return AttemptResult(**summary.model_dump(), questions=questions)


def validate_answers(data: AttemptSubmit, attempt: PracticeAttempt) -> dict[str, str]:
    question_options = {question['id']: {option['id'] for option in question['options']} for question in attempt.questions}
    selections: dict[str, str | None] = {}
    for answer in data.answers:
        question_id, option_id = answer.question_id, answer.option_id
        if question_id not in question_options or question_id in selections:
            raise HTTPException(422, 'Danh sách câu trả lời không khớp với lượt luyện tập')
        if option_id is not None and option_id not in question_options[question_id]:
            raise HTTPException(422, 'Lựa chọn không thuộc câu hỏi này')
        selections[question_id] = option_id
    return {question_id: option_id for question_id, option_id in selections.items() if option_id is not None}


@router.post('/attempts/{attempt_id}/submit', response_model=AttemptResult)
def submit_attempt(attempt_id: str, data: AttemptSubmit, user: ActiveUser, db: Database):
    attempt = own_attempt(db, user, attempt_id)
    answers = validate_answers(data, attempt)
    if attempt.submitted_at is not None:
        return attempt_result(attempt)

    correct_count = sum(answers.get(question['id']) == question['correct_option_id'] for question in attempt.questions)
    score = score_percent(correct_count, attempt.question_count)
    # Only the first valid submission can update this row. A concurrent loser reads the committed result.
    finalized = db.scalar(update(PracticeAttempt).where(
        PracticeAttempt.id == attempt_id, PracticeAttempt.owner_id == user.id, PracticeAttempt.submitted_at.is_(None),
    ).values(submitted_at=utc_now(), answers=answers, correct_count=correct_count,
             blank_count=attempt.question_count - len(answers), score=score)
        .returning(PracticeAttempt).execution_options(populate_existing=True))
    result = attempt_result(finalized if finalized is not None else own_attempt(db, user, attempt_id))
    db.commit()
    return result


@router.get('/attempts', response_model=AttemptPage)
def list_attempts(response: Response, user: ActiveUser, db: Database, limit: PageLimit = 30, offset: PageOffset = 0):
    response.headers['Cache-Control'] = 'no-store'
    attempts = db.execute(submitted_attempt_summaries(user.id)
        .order_by(PracticeAttempt.submitted_at.desc(), PracticeAttempt.id.desc()).offset(offset).limit(limit + 1)).mappings().all()
    return {'items': attempts[:limit], 'has_more': len(attempts) > limit}


@router.get('/attempts/{attempt_id}', response_model=AttemptResult)
def get_attempt(attempt_id: str, response: Response, user: ActiveUser, db: Database):
    response.headers['Cache-Control'] = 'no-store'
    attempt = own_attempt(db, user, attempt_id)
    if attempt.submitted_at is None:
        raise HTTPException(404, 'Không tìm thấy kết quả luyện tập')
    return attempt_result(attempt)


@router.delete('/attempts/{attempt_id}', status_code=204)
def abandon_attempt(attempt_id: str, user: ActiveUser, db: Database) -> None:
    removed = db.scalar(delete(PracticeAttempt).where(
        PracticeAttempt.id == attempt_id, PracticeAttempt.owner_id == user.id, PracticeAttempt.submitted_at.is_(None),
    ).returning(PracticeAttempt.id))
    if removed is None:
        own_attempt(db, user, attempt_id)
        raise HTTPException(409, 'Lượt luyện tập đã được nộp')
    db.commit()
