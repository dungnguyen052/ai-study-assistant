from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.entities import new_id, utc_now


class StudyTask(Base):
    __tablename__ = 'study_tasks'
    __table_args__ = (Index('ix_study_tasks_owner_status_deadline', 'owner_id', 'completed', 'deadline'),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    course_id: Mapped[str | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'), index=True)
    title: Mapped[str] = mapped_column(String(160))
    deadline: Mapped[date | None] = mapped_column(Date)
    completed: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
