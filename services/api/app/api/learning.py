from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.documents import readable_document_path
from app.core.database import get_db
from app.core.security import current_user
from app.models import Course, Document, LastOpened, Note, User

router = APIRouter(prefix='/learning', tags=['learning'])


class LastOpenedWrite(BaseModel):
    kind: Literal['note', 'document']
    content_id: str = Field(min_length=1, max_length=36)


class LastOpenedRead(LastOpenedWrite):
    title: str
    course_id: str | None
    course_title: str | None


@router.get('/last-opened', response_model=LastOpenedRead | None)
def get_last_opened(response: Response, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]):
    response.headers['Cache-Control'] = 'no-store'
    last = db.get(LastOpened, user.id)
    if last is None:
        return None

    if last.note_id is not None:
        kind = 'note'
        note = db.execute(select(Note.id, Note.title, Note.course_id).where(
            Note.id == last.note_id, Note.owner_id == user.id,
        )).one_or_none()
        if note is None:
            return None
        content_id, title, course_id = note
    else:
        kind = 'document'
        document = db.scalar(select(Document).where(Document.id == last.document_id, Document.owner_id == user.id))
        if document is None:
            return None
        try:
            readable_document_path(document)
        except HTTPException as exc:
            if exc.status_code == 404:
                return None
            raise
        content_id, title, course_id = document.id, document.original_name, document.course_id

    course_title = None
    if course_id is not None:
        course_title = db.scalar(select(Course.title).where(Course.id == course_id, Course.owner_id == user.id))
    return LastOpenedRead(
        kind=kind,
        content_id=content_id,
        title=title,
        course_id=course_id if course_title is not None else None,
        course_title=course_title,
    )


@router.put('/last-opened', status_code=204)
def record_last_opened(data: LastOpenedWrite, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    # Serialize changes for this account, including concurrent first opens.
    if db.scalar(select(User.id).where(User.id == user.id).with_for_update()) is None:
        raise HTTPException(status_code=401, detail='Phiên đăng nhập không hợp lệ')

    content = Note if data.kind == 'note' else Document
    owned_id = db.scalar(select(content.id).where(
        content.id == data.content_id, content.owner_id == user.id,
    ).with_for_update(read=True, key_share=True))
    if owned_id is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy học liệu')

    last = db.get(LastOpened, user.id)
    if last is None:
        last = LastOpened(user_id=user.id)
        db.add(last)
    last.note_id = owned_id if data.kind == 'note' else None
    last.document_id = owned_id if data.kind == 'document' else None
    db.commit()
