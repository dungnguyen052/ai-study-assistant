from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LastOpened(Base):
    __tablename__ = 'last_opened'
    __table_args__ = (
        CheckConstraint('(note_id IS NULL) <> (document_id IS NULL)', name='ck_last_opened_one_content'),
    )

    user_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    note_id: Mapped[str | None] = mapped_column(ForeignKey('notes.id', ondelete='CASCADE'), index=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey('documents.id', ondelete='CASCADE'), index=True)
