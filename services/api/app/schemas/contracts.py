from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field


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


class CourseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    subject: str = Field(default='Cá nhân', max_length=120)
    description: str = Field(default='', max_length=2000)


class CourseUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    subject: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class CourseRead(CourseCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: datetime


class NoteCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(default='', max_length=100000)
    course_id: str | None = None


class NoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, max_length=100000)
    course_id: str | None = None


class NoteRead(NoteCreate):
    model_config = ConfigDict(from_attributes=True)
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
