from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import current_user
from app.models import ChatMessage, Conversation, Document, DocumentChunk, MessageCitation, User
from app.schemas.contracts import (
    ChatMessageCreate,
    ChatMessageRead,
    CitationRead,
    ConversationCreate,
    ConversationRead,
    SummaryRead,
)
from app.services.ai_provider import AIQuotaError, AIServiceError
from app.services.ownership import own_conversation, own_course, own_document
from app.services.rag import GeneratedAnswer, answer_from_documents, summarize_document

router = APIRouter()


def citation_read(hit, index: int) -> CitationRead:
    excerpt = hit.chunk.content[:280].strip()
    return CitationRead(
        label=f'S{index}', chunk_id=hit.chunk.id, document_id=hit.document.id,
        document_name=hit.document.original_name, page_number=hit.chunk.page_number,
        chunk_index=hit.chunk.chunk_index, excerpt=excerpt, similarity=round(hit.similarity, 4),
    )


def message_read(db: Session, message: ChatMessage) -> ChatMessageRead:
    citations = db.execute(
        select(MessageCitation, DocumentChunk, Document)
        .join(DocumentChunk, DocumentChunk.id == MessageCitation.chunk_id)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(MessageCitation.message_id == message.id)
        .order_by(MessageCitation.label)
    ).all()
    return ChatMessageRead(
        id=message.id, role=message.role, content=message.content, model=message.model,
        created_at=message.created_at,
        citations=[CitationRead(
            label=citation.label, chunk_id=chunk.id, document_id=document.id,
            document_name=document.original_name, page_number=chunk.page_number,
            chunk_index=chunk.chunk_index, excerpt=chunk.content[:280].strip(),
            similarity=round(citation.similarity, 4),
        ) for citation, chunk, document in citations],
    )


def conversation_read(db: Session, conversation: Conversation, include_messages: bool = False) -> ConversationRead:
    messages = []
    if include_messages:
        stored = db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(ChatMessage.created_at, ChatMessage.id)
        ).all()
        messages = [message_read(db, message) for message in stored]
    return ConversationRead(
        id=conversation.id, title=conversation.title, course_id=conversation.course_id,
        document_id=conversation.document_id, created_at=conversation.created_at,
        updated_at=conversation.updated_at, messages=messages,
    )


def ai_http_error(exc: AIServiceError) -> HTTPException:
    return HTTPException(status_code=429 if isinstance(exc, AIQuotaError) else 503, detail=str(exc))


@router.get('/conversations', response_model=list[ConversationRead], tags=['ai'])
def list_conversations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    conversations = db.scalars(
        select(Conversation).where(Conversation.owner_id == user.id).order_by(Conversation.updated_at.desc())
    ).all()
    return [conversation_read(db, item) for item in conversations]


@router.post('/conversations', response_model=ConversationRead, status_code=201, tags=['ai'])
def create_conversation(payload: ConversationCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if payload.course_id and payload.document_id:
        raise HTTPException(status_code=422, detail='Chỉ được chọn môn học hoặc tài liệu')
    if payload.course_id:
        own_course(db, user, payload.course_id)
    if payload.document_id:
        own_document(db, user, payload.document_id)
    conversation = Conversation(owner_id=user.id, **payload.model_dump())
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation_read(db, conversation)


@router.get('/conversations/{conversation_id}', response_model=ConversationRead, tags=['ai'])
def get_conversation(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return conversation_read(db, own_conversation(db, user, conversation_id), include_messages=True)


@router.delete('/conversations/{conversation_id}', status_code=204, tags=['ai'])
def delete_conversation(conversation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(own_conversation(db, user, conversation_id))
    db.commit()


@router.post('/conversations/{conversation_id}/messages', response_model=ChatMessageRead, tags=['ai'])
def send_message(
    conversation_id: str,
    payload: ChatMessageCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    conversation = own_conversation(db, user, conversation_id)
    history = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.conversation_id == conversation.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(get_settings().rag_history_messages)
    ).all()[::-1]
    try:
        answer = answer_from_documents(
            db, user, payload.content, course_id=conversation.course_id,
            document_id=conversation.document_id, history=history,
            explain=payload.mode == 'explain',
        )
    except AIServiceError as exc:
        raise ai_http_error(exc) from exc

    created_at = datetime.now(timezone.utc)
    user_message = ChatMessage(
        conversation_id=conversation.id, role='user', content=payload.content, created_at=created_at,
    )
    assistant = ChatMessage(
        conversation_id=conversation.id, role='assistant', content=answer.content, model=answer.model,
        created_at=created_at + timedelta(microseconds=1),
    )
    db.add_all([user_message, assistant])
    db.flush()
    for index, hit in enumerate(answer.hits, 1):
        db.add(MessageCitation(
            message_id=assistant.id, chunk_id=hit.chunk.id,
            label=f'S{index}', similarity=hit.similarity,
        ))
    conversation.updated_at = assistant.created_at
    db.commit()
    db.refresh(assistant)
    return message_read(db, assistant)


@router.post('/documents/{document_id}/summary', response_model=SummaryRead, tags=['ai'])
def summarize(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = own_document(db, user, document_id)
    try:
        answer: GeneratedAnswer = summarize_document(db, user, document)
    except AIServiceError as exc:
        raise ai_http_error(exc) from exc
    return SummaryRead(
        content=answer.content, model=answer.model,
        citations=[citation_read(hit, index) for index, hit in enumerate(answer.hits, 1)],
    )
