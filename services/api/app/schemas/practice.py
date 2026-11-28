from datetime import UTC, datetime
from typing import Annotated, Self
from unicodedata import normalize

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator, model_validator

MAX_QUESTIONS = 100
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=36)]
QuizTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
QuestionPrompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
OptionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Explanation = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)]


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive UTC while PostgreSQL preserves the connection's timezone.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcTimestamp = Annotated[datetime, AfterValidator(as_utc)]


class QuizCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: QuizTitle
    course_id: Identifier


class QuizUpdate(QuizCreate):
    title: QuizTitle | None = None
    course_id: Identifier | None = None

    @field_validator('title', 'course_id')
    @classmethod
    def require_value_when_present(cls, value: str | None) -> str:
        if value is None:
            raise ValueError('Vui lòng nhập tên bộ câu hỏi và chọn môn học hợp lệ')
        return value


class QuestionWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    prompt: QuestionPrompt
    options: list[OptionText] = Field(min_length=2, max_length=6)
    correct_option_index: StrictInt = Field(ge=0, le=5)
    explanation: Explanation | None = None

    @field_validator('explanation')
    @classmethod
    def omit_blank_explanation(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode='after')
    def validate_options(self) -> Self:
        if self.correct_option_index >= len(self.options):
            raise ValueError('Vui lòng chọn một đáp án đúng trong các lựa chọn')
        if len({normalize('NFC', choice).casefold() for choice in self.options}) != len(self.options):
            raise ValueError('Các lựa chọn phải khác nhau')
        return self


class OptionRead(BaseModel):
    id: str
    text: str


class PracticeQuestion(BaseModel):
    id: str
    prompt: str
    options: list[OptionRead]


class QuestionRead(PracticeQuestion):
    model_config = ConfigDict(from_attributes=True)
    correct_option_id: str
    explanation: str | None


class ResultQuestion(QuestionRead):
    selected_option_id: str | None
    is_correct: bool


class QuizSummary(BaseModel):
    id: str
    title: str
    course_id: str | None
    course_title: str | None
    question_count: int
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class QuizDetail(QuizSummary):
    questions: list[QuestionRead]


class QuizPage(BaseModel):
    items: list[QuizSummary]
    has_more: bool


class AttemptAnswer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    question_id: Identifier
    option_id: Identifier | None


class AttemptSubmit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    answers: list[AttemptAnswer] = Field(max_length=MAX_QUESTIONS)


class AttemptIdentity(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    quiz_id: str | None
    source_attempt_id: str | None
    quiz_title: str
    course_id: str | None
    course_title: str | None
    started_at: UtcTimestamp


class AttemptStart(AttemptIdentity):
    questions: list[PracticeQuestion]


class AttemptSummary(AttemptIdentity):
    submitted_at: UtcTimestamp
    correct_count: int
    blank_count: int
    question_count: int
    score: float


class AttemptPage(BaseModel):
    items: list[AttemptSummary]
    has_more: bool


class AttemptResult(AttemptSummary):
    questions: list[ResultQuestion]
