from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import current_user
from app.models import StudyTask, User
from app.schemas.study_tasks import CourseId, DateOnly, StudyTaskCreate, StudyTaskPage, StudyTaskRead, StudyTaskUpdate
from app.services.ownership import own_course, own_study_task

router = APIRouter(prefix='/study-tasks', tags=['study-tasks'])


@router.get('', response_model=StudyTaskPage)
def list_study_tasks(
    response: Response,
    user: Annotated[User, Depends(current_user)],
    db: Annotated[Session, Depends(get_db)],
    course_id: CourseId | None = None,
    completed: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
    today: DateOnly | None = None,
):
    response.headers['Cache-Control'] = 'no-store'
    query = select(StudyTask).where(StudyTask.owner_id == user.id, StudyTask.completed == completed)
    if course_id is not None:
        own_course(db, user, course_id)
        query = query.where(StudyTask.course_id == course_id)

    has_due_today = None
    if today is not None and not completed:
        has_due_today = db.scalar(select(query.where(StudyTask.deadline == today).exists()))

    priority = StudyTask.updated_at.desc() if completed else StudyTask.deadline.asc().nulls_last()
    items = db.scalars(query.order_by(priority, StudyTask.created_at.desc(), StudyTask.id.desc()).offset(offset).limit(limit + 1)).all()
    return {'items': items[:limit], 'has_more': len(items) > limit, 'has_due_today': has_due_today}


@router.post('', response_model=StudyTaskRead, status_code=201)
def create_study_task(data: StudyTaskCreate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]):
    if data.course_id is not None:
        own_course(db, user, data.course_id, lock_reference=True)
    task = StudyTask(owner_id=user.id, **data.model_dump())
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get('/{task_id}', response_model=StudyTaskRead)
def get_study_task(
    task_id: str, response: Response, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
):
    response.headers['Cache-Control'] = 'no-store'
    return own_study_task(db, user, task_id)


@router.patch('/{task_id}', response_model=StudyTaskRead)
def update_study_task(
    task_id: str, data: StudyTaskUpdate, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)],
):
    if data.course_id is not None:
        # Lock the course first, matching the order used by a course deletion and its foreign key update.
        own_course(db, user, data.course_id, lock_reference=True)
    task = own_study_task(db, user, task_id, lock=True)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(task, key, value)
    db.commit()
    db.refresh(task)
    return task


@router.delete('/{task_id}', status_code=204)
def delete_study_task(task_id: str, user: Annotated[User, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> None:
    db.delete(own_study_task(db, user, task_id, lock=True))
    db.commit()
