"""Opt-in Tutor routes: local text tutor and, separately, Gemini image reading."""

from collections.abc import Callable
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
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
from app.schemas.practice import Identifier
from app.services.ownership import own_course
from app.services.vision import MAX_QUESTION, ImageExplainer, ImageTooLarge, VisionError, VisionMode, VisionReply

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


def create_vision_router(explainer: ImageExplainer) -> APIRouter:
    """POST /tutor/image: Gemini chỉ giải thích hình hoặc chép chữ. Sửa bài và trắc nghiệm do Tutor nội bộ làm trên văn bản này."""
    router = APIRouter(prefix='/tutor', tags=['tutor'])

    def clean_text(value: str | None, label: str) -> str | None:
        value = (value or '').strip() or None
        if value is not None and len(value) > MAX_QUESTION:
            raise HTTPException(status_code=422, detail=f'{label} tối đa {MAX_QUESTION} ký tự.')
        return value

    def course_of(db: Session, user: User, course_id: str | None) -> tuple[str, str] | None:
        # Chỉ dùng môn học của chính người dùng làm ngữ cảnh; môn của người khác trả 404 như các API khác.
        if not course_id:
            return None
        course = own_course(db, user, course_id)
        return course.title, course.subject

    async def read_image(file: UploadFile) -> bytes:
        image = await file.read(explainer.max_image_bytes + 1)
        if not image:
            raise HTTPException(status_code=422, detail='Ảnh đang trống. Hãy chọn ảnh khác.')
        if len(image) > explainer.max_image_bytes:
            raise HTTPException(status_code=413, detail=ImageTooLarge(explainer.max_image_mb).detail)
        return image

    @router.post('/image', response_model=VisionReply)
    async def explain_image(
        response: Response,
        user: Annotated[User, Depends(current_user)],
        db: Annotated[Session, Depends(get_db)],
        file: Annotated[UploadFile, File(description='Ảnh JPG, PNG, WebP hoặc HEIC')],
        mode: Annotated[VisionMode, Form()] = 'explain',
        question: Annotated[str | None, Form()] = None,
        course_id: Annotated[Identifier | None, Form()] = None,
    ) -> VisionReply:
        response.headers['Cache-Control'] = 'no-store'
        question = clean_text(question, 'Câu hỏi')
        course = course_of(db, user, course_id)
        image = await read_image(file)
        try:
            return await run_in_threadpool(explainer.explain, user.id, image, mode, question, course)
        except VisionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    return router
