import uuid
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import current_user
from app.models import Document, User
from app.schemas.contracts import DocumentRead
from app.services.ownership import own_course, own_document

router = APIRouter()
ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.pptx'}
MEDIA_TYPES = {'.pdf': 'application/pdf', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}

@router.get('/documents', response_model=list[DocumentRead], tags=['documents'])
def list_documents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Document).where(Document.owner_id == user.id).order_by(Document.uploaded_at.desc())).all()


@router.post('/documents', response_model=DocumentRead, status_code=201, tags=['documents'])
async def upload_document(
    file: UploadFile = File(...),
    course_id: str | None = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if course_id:
        own_course(db, user, course_id)
    raw_name = (file.filename or '').replace('\\', '/').split('/')[-1]
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS or len(raw_name) > 255:
        raise HTTPException(status_code=415, detail='Chỉ hỗ trợ PDF, DOCX, PPTX và tên file hợp lệ')
    settings = get_settings()
    content = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if not content or len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail='File trống hoặc vượt giới hạn')
    # Basic signature checks, not antivirus or deep file validation.
    if ext == '.pdf' and not content.startswith(b'%PDF-'):
        raise HTTPException(status_code=415, detail='Nội dung không phải PDF hợp lệ')
    if ext in {'.docx', '.pptx'} and not content.startswith(b'PK'):
        raise HTTPException(status_code=415, detail='File Office không đúng định dạng')
    key = f'{uuid.uuid4().hex}{ext}'
    storage_dir = Path(settings.upload_dir).resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    (storage_dir / key).write_bytes(content)
    document = Document(owner_id=user.id, course_id=course_id, original_name=raw_name, storage_key=key, size_bytes=len(content), media_type=MEDIA_TYPES[ext])
    try:
        db.add(document)
        db.commit()
        db.refresh(document)
    except Exception:
        db.rollback()
        (storage_dir / key).unlink(missing_ok=True)
        raise
    return document


@router.get('/documents/{document_id}/download', tags=['documents'])
def download_document(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = own_document(db, user, document_id)
    filepath = Path(get_settings().upload_dir).resolve() / document.storage_key
    if not filepath.is_file():
        raise HTTPException(status_code=404, detail='Không tìm thấy file trên máy chủ')
    return FileResponse(path=filepath, filename=document.original_name, media_type=document.media_type)


@router.delete('/documents/{document_id}', status_code=204, tags=['documents'])
def delete_document(document_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    document = own_document(db, user, document_id)
    filepath = Path(get_settings().upload_dir).resolve() / document.storage_key
    db.delete(document)
    db.commit()
    filepath.unlink(missing_ok=True)
