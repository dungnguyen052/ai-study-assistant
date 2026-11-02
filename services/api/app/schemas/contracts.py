from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator, model_validator


class UserCreate(BaseModel):
    email: EmailStr
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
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


LearningTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
LearningText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]


class QuizCreate(BaseModel):
    title: LearningTitle
    description: str = Field(default='', max_length=5000)
    course_id: str | None = None


class QuizUpdate(BaseModel):
    title: LearningTitle | None = None
    description: str | None = Field(default=None, max_length=5000)
    course_id: str | None = None


class QuizRead(BaseModel):
    id: str
    title: str
    description: str
    course_id: str | None
    source_type: str
    question_count: int
    created_at: datetime
    updated_at: datetime


class QuizChoiceInput(BaseModel):
    content: LearningText
    is_correct: bool = False


class QuizChoiceRead(BaseModel):
    id: str
    content: str
    is_correct: bool
    position: int


class QuizQuestionCreate(BaseModel):
    prompt: LearningText
    explanation: str = Field(default='', max_length=10000)
    choices: list[QuizChoiceInput] = Field(min_length=2, max_length=8)

    @model_validator(mode='after')
    def exactly_one_correct_choice(self):
        if sum(choice.is_correct for choice in self.choices) != 1:
            raise ValueError('Mỗi câu hỏi phải có đúng một đáp án đúng')
        return self


class QuizQuestionUpdate(QuizQuestionCreate):
    pass


class QuizQuestionRead(BaseModel):
    id: str
    prompt: str
    explanation: str
    position: int
    choices: list[QuizChoiceRead]


class QuizDetail(QuizRead):
    questions: list[QuizQuestionRead]


class QuizAnswerSubmit(BaseModel):
    question_id: str
    choice_id: str


class QuizAttemptSubmit(BaseModel):
    answers: list[QuizAnswerSubmit] = Field(default_factory=list)

    @model_validator(mode='after')
    def unique_questions(self):
        question_ids = [answer.question_id for answer in self.answers]
        if len(question_ids) != len(set(question_ids)):
            raise ValueError('Mỗi câu hỏi chỉ được trả lời một lần')
        return self


class QuizAttemptAnswerRead(BaseModel):
    question_id: str
    selected_choice_id: str | None
    is_correct: bool
    prompt: str
    selected_answer: str | None
    correct_answer: str
    explanation: str


class QuizAttemptRead(BaseModel):
    id: str
    quiz_id: str
    course_id: str | None
    correct_count: int
    total_questions: int
    score_percent: float
    submitted_at: datetime
    answers: list[QuizAttemptAnswerRead]


class FlashcardDeckCreate(BaseModel):
    title: LearningTitle
    description: str = Field(default='', max_length=5000)
    course_id: str | None = None


class FlashcardDeckUpdate(BaseModel):
    title: LearningTitle | None = None
    description: str | None = Field(default=None, max_length=5000)
    course_id: str | None = None


class FlashcardDeckRead(BaseModel):
    id: str
    title: str
    description: str
    course_id: str | None
    source_type: str
    card_count: int
    remembered_count: int
    created_at: datetime
    updated_at: datetime


class FlashcardCreate(BaseModel):
    front: LearningText
    back: LearningText


class FlashcardUpdate(FlashcardCreate):
    pass


class FlashcardRead(BaseModel):
    id: str
    front: str
    back: str
    position: int
    remembered: bool
    reviewed_at: datetime | None


class FlashcardDeckDetail(FlashcardDeckRead):
    cards: list[FlashcardRead]


class FlashcardStateUpdate(BaseModel):
    remembered: bool
