from fastapi import APIRouter
from app.api import ai, auth, courses, documents, flashcards, learning, notes, quizzes

router = APIRouter()
router.include_router(auth.router)
router.include_router(courses.router)
router.include_router(notes.router)
router.include_router(documents.router)
router.include_router(ai.router)
router.include_router(quizzes.router)
router.include_router(flashcards.router)
router.include_router(learning.router)
