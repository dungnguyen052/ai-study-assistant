from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Document, DocumentChunk
from app.services.ai_provider import AIProvider, AIServiceError, get_ai_provider


def index_document(
    document_id: str,
    *,
    force: bool = False,
    provider: AIProvider | None = None,
    session_factory=SessionLocal,
) -> bool:
    """Index one saved document. A single commit prevents partially indexed documents."""
    with session_factory() as db:
        document = db.get(Document, document_id)
        if not document:
            return False
        if document.processing_status != 'ready':
            document.indexing_status = 'failed'
            document.indexing_error = 'Nội dung tài liệu chưa sẵn sàng để lập chỉ mục.'
            db.commit()
            return False
        settings = get_settings()
        chunks = db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id, DocumentChunk.owner_id == document.owner_id)
            .order_by(DocumentChunk.chunk_index)
        ).all()
        if (
            not force
            and document.indexing_status == 'ready'
            and document.embedding_model == settings.embedding_model
            and document.embedding_dimensions == settings.embedding_dimensions
            and chunks
            and all(
                chunk.embedding is not None and chunk.embedding_model == settings.embedding_model
                for chunk in chunks
            )
        ):
            return True
        if not force and document.indexing_status == 'processing':
            return False

        document.indexing_status = 'processing'
        document.indexing_error = None
        document.indexing_started_at = datetime.now(timezone.utc)
        document.indexed_at = None
        db.commit()

        try:
            provider = provider or get_ai_provider()
            if not chunks:
                raise AIServiceError('Tài liệu không có nội dung để lập chỉ mục.')
            embedded_at = datetime.now(timezone.utc)
            for chunk in chunks:
                chunk.embedding = provider.embed_document(chunk.content, document.original_name)
                chunk.embedding_model = settings.embedding_model
                chunk.embedded_at = embedded_at
            document.indexing_status = 'ready'
            document.indexing_error = None
            document.embedding_model = settings.embedding_model
            document.embedding_dimensions = settings.embedding_dimensions
            document.indexed_at = embedded_at
            db.commit()
            return True
        except Exception as exc:
            db.rollback()
            document = db.get(Document, document_id)
            if document:
                document.indexing_status = 'failed'
                document.indexing_error = str(exc)[:255] if isinstance(exc, AIServiceError) else 'Không thể lập chỉ mục tài liệu.'
                document.embedding_model = None
                document.embedding_dimensions = None
                document.indexed_at = None
                db.commit()
            return False


def index_document_task(document_id: str, force: bool = False):
    index_document(document_id, force=force)
