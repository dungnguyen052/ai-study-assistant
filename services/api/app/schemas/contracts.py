from datetime import datetime
from typing import Annotated

from pydantic import UUID4, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = 'bearer'


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: EmailStr
    full_name: str
    created_at: datetime


class SessionResponse(TokenResponse):
    session_id: str
    user: UserRead
    refresh_token: str | None = None


class SessionInput(BaseModel):
    session_id: str | None = Field(default=None, max_length=36)


class RefreshInput(SessionInput):
    attempt: UUID4


CourseText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class CourseCreate(BaseModel):
    title: CourseText
    subject: CourseText = 'Cá nhân'
    description: str = Field(default='', max_length=2000)


class CourseUpdate(BaseModel):
    title: CourseText | None = None
    subject: CourseText | None = None
    description: str | None = Field(default=None, max_length=2000)


class CourseRead(CourseCreate):
    model_config = ConfigDict(from_attributes=True)
    # Keep existing records readable; normalization applies only to new writes.
    title: str = Field(min_length=1, max_length=120)
    subject: str = Field(default='Cá nhân', max_length=120)
    id: str
    created_at: datetime


NoteTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class NoteCreate(BaseModel):
    title: NoteTitle
    content: str = Field(default='', max_length=100000)
    course_id: str | None = None


class NoteUpdate(BaseModel):
    title: NoteTitle | None = None
    content: str | None = Field(default=None, max_length=100000)
    course_id: str | None = None

    @field_validator('title', 'content')
    @classmethod
    def reject_null_text(cls, value: str | None) -> str:
        if value is None:
            raise ValueError('Title and content cannot be null')
        return value


class NoteRead(NoteCreate):
    model_config = ConfigDict(from_attributes=True)
    # Keep existing records readable; normalization applies only to new writes.
    title: str = Field(min_length=1, max_length=160)
    id: str
    updated_at: datetime


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    original_name: str
    course_id: str | None
    media_type: str
    size_bytes: int
    uploaded_at: datetime
