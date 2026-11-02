from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import Quiz, QuizAttempt, QuizAttemptAnswer, QuizChoice, QuizQuestion, User
from app.schemas.contracts import (
    QuizAttemptRead, QuizAttemptSubmit, QuizCreate, QuizDetail, QuizQuestionCreate,
    QuizQuestionRead, QuizQuestionUpdate, QuizRead, QuizUpdate,
)
from app.services.ownership import own_course, own_quiz, own_quiz_question

router = APIRouter()


def question_read(db: Session, question: QuizQuestion) -> dict:
    choices = db.scalars(select(QuizChoice).where(QuizChoice.question_id == question.id).order_by(QuizChoice.position)).all()
    return {
        'id': question.id, 'prompt': question.prompt, 'explanation': question.explanation,
        'position': question.position,
        'choices': [{'id': choice.id, 'content': choice.content, 'is_correct': choice.is_correct, 'position': choice.position} for choice in choices],
    }


def quiz_read(db: Session, quiz: Quiz, include_questions: bool = False) -> dict:
    questions = db.scalars(select(QuizQuestion).where(QuizQuestion.quiz_id == quiz.id).order_by(QuizQuestion.position)).all()
    result = {
        'id': quiz.id, 'title': quiz.title, 'description': quiz.description, 'course_id': quiz.course_id,
        'source_type': quiz.source_type, 'question_count': len(questions),
        'created_at': quiz.created_at, 'updated_at': quiz.updated_at,
    }
    if include_questions:
        result['questions'] = [question_read(db, question) for question in questions]
    return result


def attempt_read(db: Session, attempt: QuizAttempt) -> dict:
    answers = db.scalars(
        select(QuizAttemptAnswer).where(QuizAttemptAnswer.attempt_id == attempt.id).order_by(QuizAttemptAnswer.id)
    ).all()
    return {
        'id': attempt.id, 'quiz_id': attempt.quiz_id, 'course_id': attempt.course_id,
        'correct_count': attempt.correct_count, 'total_questions': attempt.total_questions,
        'score_percent': attempt.score_percent, 'submitted_at': attempt.submitted_at,
        'answers': [{
            'question_id': answer.question_id, 'selected_choice_id': answer.selected_choice_id,
            'is_correct': answer.is_correct, 'prompt': answer.prompt_snapshot,
            'selected_answer': answer.selected_answer_snapshot, 'correct_answer': answer.correct_answer_snapshot,
            'explanation': answer.explanation_snapshot,
        } for answer in answers],
    }


@router.get('/quizzes', response_model=list[QuizRead], tags=['quizzes'])
def list_quizzes(course_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Quiz).where(Quiz.owner_id == user.id)
    if course_id is not None:
        own_course(db, user, course_id)
        query = query.where(Quiz.course_id == course_id)
    return [quiz_read(db, quiz) for quiz in db.scalars(query.order_by(Quiz.updated_at.desc())).all()]


@router.post('/quizzes', response_model=QuizRead, status_code=201, tags=['quizzes'])
def create_quiz(data: QuizCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.course_id:
        own_course(db, user, data.course_id)
    quiz = Quiz(owner_id=user.id, **data.model_dump())
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    return quiz_read(db, quiz)


@router.get('/quizzes/{quiz_id}', response_model=QuizDetail, tags=['quizzes'])
def get_quiz(quiz_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return quiz_read(db, own_quiz(db, user, quiz_id), include_questions=True)


@router.patch('/quizzes/{quiz_id}', response_model=QuizRead, tags=['quizzes'])
def update_quiz(quiz_id: str, data: QuizUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    quiz = own_quiz(db, user, quiz_id)
    updates = data.model_dump(exclude_unset=True)
    if updates.get('course_id') is not None:
        own_course(db, user, updates['course_id'])
    for key, value in updates.items():
        setattr(quiz, key, value)
    db.commit()
    db.refresh(quiz)
    return quiz_read(db, quiz)


@router.delete('/quizzes/{quiz_id}', status_code=204, tags=['quizzes'])
def delete_quiz(quiz_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_quiz(db, user, quiz_id))
    db.commit()


@router.post('/quizzes/{quiz_id}/questions', response_model=QuizQuestionRead, status_code=201, tags=['quizzes'])
def create_question(quiz_id: str, data: QuizQuestionCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    own_quiz(db, user, quiz_id)
    position = db.scalar(select(func.count()).select_from(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id)) or 0
    question = QuizQuestion(quiz_id=quiz_id, prompt=data.prompt, explanation=data.explanation, position=position)
    db.add(question)
    db.flush()
    db.add_all([
        QuizChoice(question_id=question.id, content=choice.content, is_correct=choice.is_correct, position=index)
        for index, choice in enumerate(data.choices)
    ])
    db.commit()
    db.refresh(question)
    return question_read(db, question)


@router.patch('/quizzes/{quiz_id}/questions/{question_id}', response_model=QuizQuestionRead, tags=['quizzes'])
def update_question(quiz_id: str, question_id: str, data: QuizQuestionUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    question = own_quiz_question(db, user, quiz_id, question_id)
    question.prompt = data.prompt
    question.explanation = data.explanation
    for choice in db.scalars(select(QuizChoice).where(QuizChoice.question_id == question.id)).all():
        db.delete(choice)
    db.flush()
    db.add_all([
        QuizChoice(question_id=question.id, content=choice.content, is_correct=choice.is_correct, position=index)
        for index, choice in enumerate(data.choices)
    ])
    db.commit()
    db.refresh(question)
    return question_read(db, question)


@router.delete('/quizzes/{quiz_id}/questions/{question_id}', status_code=204, tags=['quizzes'])
def delete_question(quiz_id: str, question_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    question = own_quiz_question(db, user, quiz_id, question_id)
    deleted_position = question.position
    db.delete(question)
    db.flush()
    remaining = db.scalars(
        select(QuizQuestion).where(QuizQuestion.quiz_id == quiz_id, QuizQuestion.position > deleted_position).order_by(QuizQuestion.position)
    ).all()
    for item in remaining:
        item.position -= 1
    db.commit()


@router.post('/quizzes/{quiz_id}/attempts', response_model=QuizAttemptRead, status_code=201, tags=['quizzes'])
def submit_attempt(quiz_id: str, data: QuizAttemptSubmit, user: User = Depends(current_user), db: Session = Depends(get_db)):
    quiz = own_quiz(db, user, quiz_id)
    questions = db.scalars(select(QuizQuestion).where(QuizQuestion.quiz_id == quiz.id).order_by(QuizQuestion.position)).all()
    if not questions:
        raise HTTPException(status_code=409, detail='Quiz chưa có câu hỏi')
    submitted = {answer.question_id: answer.choice_id for answer in data.answers}
    known_question_ids = {question.id for question in questions}
    if not set(submitted).issubset(known_question_ids):
        raise HTTPException(status_code=422, detail='Câu trả lời không thuộc quiz này')

    answer_rows = []
    correct_count = 0
    for question in questions:
        choices = db.scalars(select(QuizChoice).where(QuizChoice.question_id == question.id).order_by(QuizChoice.position)).all()
        correct_choice = next(choice for choice in choices if choice.is_correct)
        selected_id = submitted.get(question.id)
        selected_choice = next((choice for choice in choices if choice.id == selected_id), None)
        if selected_id and not selected_choice:
            raise HTTPException(status_code=422, detail='Đáp án không thuộc câu hỏi')
        is_correct = selected_choice is not None and selected_choice.id == correct_choice.id
        correct_count += int(is_correct)
        answer_rows.append((question, selected_choice, correct_choice, is_correct))

    total = len(questions)
    attempt = QuizAttempt(
        quiz_id=quiz.id, owner_id=user.id, course_id=quiz.course_id,
        correct_count=correct_count, total_questions=total, score_percent=round(correct_count * 100 / total, 2),
    )
    db.add(attempt)
    db.flush()
    db.add_all([
        QuizAttemptAnswer(
            attempt_id=attempt.id, question_id=question.id,
            selected_choice_id=selected_choice.id if selected_choice else None,
            is_correct=is_correct, prompt_snapshot=question.prompt,
            selected_answer_snapshot=selected_choice.content if selected_choice else None,
            correct_answer_snapshot=correct_choice.content, explanation_snapshot=question.explanation,
        )
        for question, selected_choice, correct_choice, is_correct in answer_rows
    ])
    db.commit()
    db.refresh(attempt)
    return attempt_read(db, attempt)


@router.get('/quiz-attempts', response_model=list[QuizAttemptRead], tags=['quizzes'])
def list_attempts(quiz_id: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(QuizAttempt).where(QuizAttempt.owner_id == user.id)
    if quiz_id is not None:
        own_quiz(db, user, quiz_id)
        query = query.where(QuizAttempt.quiz_id == quiz_id)
    attempts = db.scalars(query.order_by(QuizAttempt.submitted_at.desc())).all()
    return [attempt_read(db, attempt) for attempt in attempts]
