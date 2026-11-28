from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Course, Document, Note, StudyTask, User


def own_course(db: Session, user: User, course_id: str, *, lock_reference: bool = False) -> Course:
    query = select(Course).where(Course.id == course_id, Course.owner_id == user.id)
    if lock_reference:
        query = query.with_for_update(read=True, key_share=True)
    course = db.scalar(query)
    if not course:
        raise HTTPException(status_code=404, detail='Không tìm thấy môn học')
    return course


def own_note(db: Session, user: User, note_id: str) -> Note:
    note = db.scalar(select(Note).where(Note.id == note_id, Note.owner_id == user.id))
    if not note:
        raise HTTPException(status_code=404, detail='Không tìm thấy ghi chú')
    return note


def own_document(db: Session, user: User, document_id: str) -> Document:
    document = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == user.id))
    if not document:
        raise HTTPException(status_code=404, detail='Không tìm thấy tài liệu')
    return document


def own_study_task(db: Session, user: User, task_id: str, *, lock: bool = False) -> StudyTask:
    query = select(StudyTask).where(StudyTask.id == task_id, StudyTask.owner_id == user.id)
    if lock:
        query = query.with_for_update()
    task = db.scalar(query)
    if task is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy nhiệm vụ')
    return task
