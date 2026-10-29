from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator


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
    processing_status: str
    processing_error: str | None
    indexing_status: str
    indexing_error: str | None
    embedding_model: str | None
    embedding_dimensions: int | None
    uploaded_at: datetime


class DocumentChunkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    document_id: str
    course_id: str | None
    chunk_index: int
    content: str
    page_number: int | None
    start_offset: int
    end_offset: int


class ConversationCreate(BaseModel):
    title: str = Field(default='Cuộc trò chuyện mới', min_length=1, max_length=160)
    course_id: str | None = None
    document_id: str | None = None

    @field_validator('title')
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError('Tiêu đề không được để trống')
        return normalized


class CitationRead(BaseModel):
    label: str
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int | None
    chunk_index: int
    excerpt: str
    similarity: float


class ChatMessageRead(BaseModel):
    id: str
    role: Literal['user', 'assistant']
    content: str
    model: str | None
    created_at: datetime
    citations: list[CitationRead] = Field(default_factory=list)


class ConversationRead(BaseModel):
    id: str
    title: str
    course_id: str | None
    document_id: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageRead] = Field(default_factory=list)


class ChatMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    mode: Literal['question', 'explain'] = 'question'

    @field_validator('content')
    @classmethod
    def normalize_content(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError('Câu hỏi không được để trống')
        return normalized


class SummaryRead(BaseModel):
    content: str
    model: str
    citations: list[CitationRead]
