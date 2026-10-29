import uuid
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import current_user
from app.models import Document, DocumentChunk, User
from app.schemas.contracts import DocumentChunkRead, DocumentRead
from app.services.ownership import own_course, own_document
from app.services.document_processing import process_document
from app.services.indexing import index_document_task

router = APIRouter()
ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.pptx'}
MEDIA_TYPES = {
    '.pdf': 'application/pdf',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
}
OFFICE_PARTS = {
    '.docx': ('word/document.xml', 'wordprocessingml', 'document'),
    '.pptx': ('ppt/presentation.xml', 'presentationml', 'presentation'),
}


def valid_office_file(content: bytes, extension: str, max_size: int) -> bool:
    """Check the expected OOXML part without extracting an unbounded archive."""
    part_name, vocabulary, root_name = OFFICE_PARTS[extension]
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(entry.file_size for entry in entries) > max_size * 20:
                return False
            types = archive.getinfo('[Content_Types].xml')
            part = archive.getinfo(part_name)
            if types.flag_bits & 1 or part.flag_bits & 1 or not types.file_size or not part.file_size:
                return False
            types_root = ElementTree.fromstring(archive.read(types))
            document_root = ElementTree.fromstring(archive.read(part))
            return (
                types_root.tag == '{http://schemas.openxmlformats.org/package/2006/content-types}Types'
                and document_root.tag in {
                    f'{{http://schemas.openxmlformats.org/{vocabulary}/2006/main}}{root_name}',
                    f'{{http://purl.oclc.org/ooxml/{vocabulary}/main}}{root_name}',
                }
            )
    except (BadZipFile, KeyError, ElementTree.ParseError, RuntimeError, NotImplementedError, EOFError, OSError, ZlibError, LookupError):
        return False


@router.get('/documents', response_model=list[DocumentRead], tags=['documents'])
def list_documents(
    course_id: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    query = select(Document).where(Document.owner_id == user.id)
    if course_id is not None:
        own_course(db, user, course_id)
        query = query.where(Document.course_id == course_id)
    return db.scalars(query.order_by(Document.uploaded_at.desc())).all()


@router.post('/documents', response_model=DocumentRead, status_code=201, tags=['documents'])
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    course_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    course_id = course_id or None
    if course_id:
        own_course(db, user, course_id)
    raw_name = (file.filename or '').replace('\\', '/').split('/')[-1]
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS or len(raw_name) > 255 or any(ord(character) < 32 for character in raw_name):
        raise HTTPException(status_code=415, detail='Chỉ hỗ trợ PDF, DOCX, PPTX và tên file hợp lệ')
    settings = get_settings()
    max_size = settings.max_upload_mb * 1024 * 1024
    try:
        content = await file.read(max_size + 1)
    except OSError as exc:
        raise HTTPException(status_code=503, detail='Không đọc được file tải lên. Vui lòng thử lại') from exc
    if not content or len(content) > max_size:
        raise HTTPException(status_code=413, detail='File trống hoặc vượt giới hạn')
    # Basic format checks, not antivirus or complete document validation.
    if ext == '.pdf' and not content.startswith(b'%PDF-'):
        raise HTTPException(status_code=415, detail='Nội dung không phải PDF hợp lệ')
    if ext in OFFICE_PARTS and not valid_office_file(content, ext, max_size):
        raise HTTPException(status_code=415, detail='File Office không đúng định dạng')
    key = f'{uuid.uuid4().hex}{ext}'
    storage_dir = Path(settings.upload_dir).resolve()
    filepath = storage_dir / key
    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
        filepath.write_bytes(content)
    except OSError as exc:
        with suppress(OSError):
            filepath.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail='Không lưu được file. Vui lòng thử lại') from exc
    document = Document(owner_id=user.id, course_id=course_id, original_name=raw_name, storage_key=key, size_bytes=len(content), media_type=MEDIA_TYPES[ext])
    try:
        db.add(document)
        db.flush()
        result = process_document(content, ext)
        document.processing_status = result.status
        document.processing_error = result.error
        if result.status != 'ready':
            document.indexing_status = 'failed'
            document.indexing_error = 'Nội dung tài liệu chưa sẵn sàng để lập chỉ mục.'
        db.add_all([
            DocumentChunk(
                document_id=document.id,
                owner_id=user.id,
                course_id=course_id,
                chunk_index=index,
                content=chunk.content,
                page_number=chunk.page_number,
                start_offset=chunk.start_offset,
                end_offset=chunk.end_offset,
            )
            for index, chunk in enumerate(result.chunks)
        ])
        db.commit()
    except Exception:
        db.rollback()
        with suppress(OSError):
            filepath.unlink(missing_ok=True)
        raise
    db.refresh(document)
    if document.processing_status == 'ready' and get_settings().ai_enabled and get_settings().ai_auto_index:
        background_tasks.add_task(index_document_task, document.id)
    return document


@router.get('/documents/{document_id}/chunks', response_model=list[DocumentChunkRead], tags=['documents'])
def list_document_chunks(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    own_document(db, user, document_id)
    return db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document_id, DocumentChunk.owner_id == user.id)
        .order_by(DocumentChunk.chunk_index)
    ).all()


@router.post('/documents/{document_id}/index', response_model=DocumentRead, status_code=202, tags=['documents'])
def queue_document_index(
    document_id: str,
    background_tasks: BackgroundTasks,
    reindex: bool = False,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    document = own_document(db, user, document_id)
    if not get_settings().ai_enabled:
        raise HTTPException(status_code=503, detail='AI chưa được cấu hình trên máy chủ')
    if document.processing_status != 'ready':
        raise HTTPException(status_code=409, detail='Nội dung tài liệu chưa sẵn sàng để lập chỉ mục')
    if document.indexing_status == 'processing':
        started = document.indexing_started_at
        if started and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        stale = started is None or started < datetime.now(timezone.utc) - timedelta(minutes=10)
        if not reindex or not stale:
            raise HTTPException(status_code=409, detail='Tài liệu đang được lập chỉ mục; chỉ thử lại khi trạng thái đã kẹt quá 10 phút')
    if document.indexing_status == 'ready' and not reindex:
        return document
    document.indexing_status = 'pending'
    document.indexing_error = None
    db.commit()
    db.refresh(document)
    background_tasks.add_task(index_document_task, document.id, reindex)
    return document


@router.get('/documents/{document_id}/download', tags=['documents'])
def download_document(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = own_document(db, user, document_id)
    filepath = Path(get_settings().upload_dir).resolve() / document.storage_key
    try:
        if not filepath.is_file():
            raise HTTPException(status_code=404, detail='Không tìm thấy file trên máy chủ')
    except OSError as exc:
        raise HTTPException(status_code=503, detail='Không đọc được file. Vui lòng thử lại') from exc
    return FileResponse(path=filepath, filename=document.original_name, media_type=document.media_type)


@router.delete('/documents/{document_id}', status_code=204, tags=['documents'])
def delete_document(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = own_document(db, user, document_id)
    filepath = Path(get_settings().upload_dir).resolve() / document.storage_key
    content = None
    try:
        # Retain the content until commit, so a failed database commit can restore it.
        content = filepath.read_bytes() if filepath.is_file() else None
        db.delete(document)
        db.flush()
        filepath.unlink(missing_ok=True)
        db.commit()
    except Exception as exc:
        db.rollback()
        if content is not None and not filepath.exists():
            filepath.write_bytes(content)
        if isinstance(exc, OSError):
            raise HTTPException(status_code=503, detail='Không xóa được file. Vui lòng thử lại') from exc
        raise
