from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import current_user
from app.models import Course, User
from app.schemas.contracts import CourseCreate, CourseRead, CourseUpdate
from app.services.ownership import own_course

router = APIRouter()

@router.get('/courses', response_model=list[CourseRead], tags=['workspace'])
def list_courses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Course).where(Course.owner_id == user.id).order_by(Course.created_at.desc())).all()


@router.post('/courses', response_model=CourseRead, status_code=201, tags=['workspace'])
def create_course(data: CourseCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    course = Course(owner_id=user.id, **data.model_dump())
    db.add(course)
    db.commit()
    db.refresh(course)
    return course


@router.get('/courses/{course_id}', response_model=CourseRead, tags=['workspace'])
def get_course(course_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return own_course(db, user, course_id)


@router.patch('/courses/{course_id}', response_model=CourseRead, tags=['workspace'])
def update_course(course_id: str, data: CourseUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    course = own_course(db, user, course_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(course, key, value)
    db.commit()
    db.refresh(course)
    return course


@router.delete('/courses/{course_id}', status_code=204, tags=['workspace'])
def delete_course(course_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_course(db, user, course_id))
    db.commit()


