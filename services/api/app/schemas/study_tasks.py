import re
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, StrictBool, StringConstraints, field_validator


def parse_date_only(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('Ngày phải có định dạng YYYY-MM-DD')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('Ngày không hợp lệ') from exc


DateOnly = Annotated[date, BeforeValidator(parse_date_only)]
CourseId = Annotated[str, StringConstraints(min_length=1, max_length=36)]
TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class StudyTaskCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: TaskTitle
    course_id: CourseId | None = None
    deadline: DateOnly | None = None


class StudyTaskUpdate(StudyTaskCreate):
    title: TaskTitle | None = None
    completed: StrictBool | None = None

    @field_validator('title', 'completed')
    @classmethod
    def reject_null_required_values(cls, value: str | bool | None) -> str | bool:
        if value is None:
            raise ValueError('Tiêu đề và trạng thái hoàn thành phải có giá trị')
        return value


class StudyTaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    course_id: str | None
    deadline: date | None
    completed: bool
    created_at: datetime
    updated_at: datetime


class StudyTaskPage(BaseModel):
    items: list[StudyTaskRead]
    has_more: bool
    has_due_today: bool | None
