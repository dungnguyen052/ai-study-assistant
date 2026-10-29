import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, User
from app.services.ownership import own_course, own_document


@dataclass(frozen=True)
class SearchHit:
    chunk: DocumentChunk
    document: Document
    similarity: float


def _cosine(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right))
    denominator = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return numerator / denominator if denominator else 0.0


def semantic_search(
    db: Session,
    user: User,
    query_vector: list[float],
    *,
    course_id: str | None = None,
    document_id: str | None = None,
    limit: int = 6,
    min_similarity: float = 0.45,
) -> list[SearchHit]:
    if course_id and document_id:
        raise ValueError('Chỉ được chọn môn học hoặc tài liệu.')
    if course_id:
        own_course(db, user, course_id)
    if document_id:
        own_document(db, user, document_id)

    filters = [
        DocumentChunk.owner_id == user.id,
        DocumentChunk.embedding.is_not(None),
        Document.owner_id == user.id,
        Document.processing_status == 'ready',
        Document.indexing_status == 'ready',
    ]
    if course_id:
        filters.append(DocumentChunk.course_id == course_id)
    if document_id:
        filters.append(DocumentChunk.document_id == document_id)

    if db.bind and db.bind.dialect.name == 'postgresql':
        distance = DocumentChunk.embedding.cosine_distance(query_vector)
        rows = db.execute(
            select(DocumentChunk, Document, distance.label('distance'))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(*filters)
            .order_by(distance)
            .limit(limit)
        ).all()
        hits = [SearchHit(chunk, document, max(-1.0, min(1.0, 1.0 - float(distance_value)))) for chunk, document, distance_value in rows]
    else:
        rows = db.execute(
            select(DocumentChunk, Document)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(*filters)
        ).all()
        hits = sorted(
            (SearchHit(chunk, document, _cosine(list(chunk.embedding), query_vector)) for chunk, document in rows),
            key=lambda hit: hit.similarity,
            reverse=True,
        )[:limit]
    return [hit for hit in hits if hit.similarity >= min_similarity]
