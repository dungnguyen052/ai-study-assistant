from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Conversation, Course, Document, Note, User


def own_course(db: Session, user: User, course_id: str) -> Course:
    course = db.scalar(select(Course).where(Course.id == course_id, Course.owner_id == user.id))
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


def own_conversation(db: Session, user: User, conversation_id: str) -> Conversation:
    conversation = db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.owner_id == user.id))
    if not conversation:
        raise HTTPException(status_code=404, detail='Không tìm thấy cuộc trò chuyện')
    return conversation
