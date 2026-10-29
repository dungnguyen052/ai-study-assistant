from fastapi import APIRouter
from app.api import ai, auth, courses, documents, notes

router = APIRouter()
router.include_router(auth.router)
router.include_router(courses.router)
router.include_router(notes.router)
router.include_router(documents.router)
router.include_router(ai.router)
