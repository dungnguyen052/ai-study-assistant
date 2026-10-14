from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import current_user
from app.models import Note, User
from app.schemas.contracts import NoteCreate, NoteRead, NoteUpdate
from app.services.ownership import own_course, own_note

router = APIRouter()

@router.get('/notes', response_model=list[NoteRead], tags=['notes'])
def list_notes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Note).where(Note.owner_id == user.id).order_by(Note.updated_at.desc())).all()


@router.post('/notes', response_model=NoteRead, status_code=201, tags=['notes'])
def create_note(data: NoteCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.course_id:
        own_course(db, user, data.course_id)
    note = Note(owner_id=user.id, **data.model_dump())
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


@router.patch('/notes/{note_id}', response_model=NoteRead, tags=['notes'])
def update_note(note_id: str, data: NoteUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    note = own_note(db, user, note_id)
    updates = data.model_dump(exclude_unset=True)
    if updates.get('course_id'):
        own_course(db, user, updates['course_id'])
    for key, value in updates.items():
        setattr(note, key, value)
    db.commit()
    db.refresh(note)
    return note


@router.delete('/notes/{note_id}', status_code=204, tags=['notes'])
def delete_note(note_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_note(db, user, note_id))
    db.commit()


