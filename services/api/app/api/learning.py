from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import (
    Course, Document, Flashcard, FlashcardDeck, FlashcardLearningState, Note, Quiz,
    QuizAttempt, User,
)

router = APIRouter()


def scalar_count(db: Session, model, owner_id: str) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.owner_id == owner_id)) or 0


@router.get('/learning/progress', tags=['learning'])
def learning_progress(user: User = Depends(current_user), db: Session = Depends(get_db)):
    attempts = db.scalars(
        select(QuizAttempt).where(QuizAttempt.owner_id == user.id).order_by(QuizAttempt.submitted_at.desc())
    ).all()
    states = db.scalars(select(FlashcardLearningState).where(FlashcardLearningState.owner_id == user.id)).all()
    courses = db.scalars(select(Course).where(Course.owner_id == user.id).order_by(Course.title)).all()

    attempt_by_course: dict[str, list[QuizAttempt]] = {}
    for attempt in attempts:
        if attempt.course_id:
            attempt_by_course.setdefault(attempt.course_id, []).append(attempt)

    reviewed_by_course: dict[str, list[FlashcardLearningState]] = {}
    if states:
        rows = db.execute(
            select(FlashcardDeck.course_id, FlashcardLearningState)
            .join(Flashcard, Flashcard.deck_id == FlashcardDeck.id)
            .join(FlashcardLearningState, FlashcardLearningState.card_id == Flashcard.id)
            .where(FlashcardLearningState.owner_id == user.id, FlashcardDeck.owner_id == user.id)
        ).all()
        for course_id, state in rows:
            if course_id:
                reviewed_by_course.setdefault(course_id, []).append(state)

    total_answers = sum(attempt.total_questions for attempt in attempts)
    total_correct = sum(attempt.correct_count for attempt in attempts)
    return {
        'quiz': {
            'attempt_count': len(attempts),
            'correct_answers': total_correct,
            'total_answers': total_answers,
            'correct_rate': round(total_correct * 100 / total_answers, 2) if total_answers else 0,
            'average_score': round(sum(attempt.score_percent for attempt in attempts) / len(attempts), 2) if attempts else 0,
            'recent_attempts': [{
                'id': attempt.id, 'quiz_id': attempt.quiz_id, 'course_id': attempt.course_id,
                'correct_count': attempt.correct_count, 'total_questions': attempt.total_questions,
                'score_percent': attempt.score_percent, 'submitted_at': attempt.submitted_at,
            } for attempt in attempts[:20]],
        },
        'flashcards': {
            'studied_count': len(states),
            'remembered_count': sum(state.remembered for state in states),
            'not_remembered_count': sum(not state.remembered for state in states),
        },
        'courses': [{
            'course_id': course.id,
            'title': course.title,
            'quiz_attempt_count': len(attempt_by_course.get(course.id, [])),
            'average_quiz_score': round(
                sum(attempt.score_percent for attempt in attempt_by_course.get(course.id, [])) / len(attempt_by_course[course.id]), 2
            ) if attempt_by_course.get(course.id) else 0,
            'flashcards_studied': len(reviewed_by_course.get(course.id, [])),
            'flashcards_remembered': sum(state.remembered for state in reviewed_by_course.get(course.id, [])),
        } for course in courses],
    }


@router.get('/dashboard', tags=['learning'])
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    progress = learning_progress(user, db)
    return {
        'counts': {
            'courses': scalar_count(db, Course, user.id),
            'notes': scalar_count(db, Note, user.id),
            'documents': scalar_count(db, Document, user.id),
            'quizzes': scalar_count(db, Quiz, user.id),
            'flashcard_decks': scalar_count(db, FlashcardDeck, user.id),
        },
        'learning': {
            'quiz_attempt_count': progress['quiz']['attempt_count'],
            'average_quiz_score': progress['quiz']['average_score'],
            'flashcards_studied': progress['flashcards']['studied_count'],
            'flashcards_remembered': progress['flashcards']['remembered_count'],
        },
    }
