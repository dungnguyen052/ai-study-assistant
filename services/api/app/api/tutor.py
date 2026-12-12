"""Opt-in Tutor routes for a configured local model provider and reference resolver."""

from collections.abc import Callable
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import User
from app.services.tutor_engine import (
    PracticeOracle,
    QuizGenerateReply,
    QuizGenerateRequest,
    TutorEngine,
    TutorReply,
    TutorRequest,
)

OracleResolver = Callable[[Session, User, TutorRequest], PracticeOracle | None]


def create_tutor_router(engine: TutorEngine, *, resolve_oracle: OracleResolver | None = None) -> APIRouter:
    """Mount this separately after wiring the accepted model and trusted practice references."""
    router = APIRouter(prefix='/tutor', tags=['tutor'])

    @router.post('/answer', response_model=TutorReply)
    def answer(
        data: TutorRequest,
        response: Response,
        user: Annotated[User, Depends(current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> TutorReply:
        response.headers['Cache-Control'] = 'no-store'
        oracle = partial(resolve_oracle, db, user, data) if resolve_oracle is not None else None
        try:
            return engine.answer(db, user, data, oracle=oracle)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=503, detail='Gia sư chưa thể phản hồi. Bạn có thể thử lại sau.') from exc

    @router.post('/generate-quiz', response_model=QuizGenerateReply)
    def generate_quiz(
        data: QuizGenerateRequest,
        response: Response,
        user: Annotated[User, Depends(current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> QuizGenerateReply:
        response.headers['Cache-Control'] = 'no-store'
        try:
            return engine.generate_quiz(db, user, data)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=503, detail='Gia sư chưa thể tạo câu hỏi lúc này. Bạn có thể thử lại sau.') from exc

    return router
