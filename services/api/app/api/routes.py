from fastapi import APIRouter

from app.api import auth, courses, documents, learning, notes, practice, progress, study_tasks

router = APIRouter()
router.include_router(auth.router)
router.include_router(courses.router)
router.include_router(notes.router)
router.include_router(documents.router)
router.include_router(learning.router)
router.include_router(study_tasks.router)
router.include_router(practice.router)
router.include_router(progress.router)
