from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document as DocxFile
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile
from test_foundation import auth

from app.api.documents import MEDIA_TYPES, valid_office_file
from app.core.config import get_settings


def pdf_bytes():
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>',
        b'<< /Length 0 >>\nstream\n\nendstream',
    ]
    content = b'%PDF-1.4\n'
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(len(content))
        content += f'{index} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(content)
    content += b'xref\n0 5\n0000000000 65535 f \n'
    content += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets)
    return content + f'trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()


def office_bytes(extension):
    part, root, vocabulary, body = {
        '.docx': ('word/document.xml', 'document', 'wordprocessingml', '<m:body><m:p><m:r><m:t>Study</m:t></m:r></m:p></m:body>'),
        '.pptx': ('ppt/presentation.xml', 'presentation', 'presentationml', '<m:sldIdLst/>'),
    }[extension]
    namespace = 'http://schemas.openxmlformats.org'
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', (
            f'<Types xmlns="{namespace}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/{part}" ContentType="{MEDIA_TYPES[extension]}.main+xml"/>'
            '</Types>'
        ))
        archive.writestr('_rels/.rels', (
            f'<Relationships xmlns="{namespace}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{namespace}/officeDocument/2006/relationships/officeDocument" Target="{part}"/>'
            '</Relationships>'
        ))
        archive.writestr(part, f'<m:{root} xmlns:m="{namespace}/{vocabulary}/2006/main">{body}</m:{root}>')
    return buffer.getvalue()


def text_pdf_bytes(text='Knowledge for retrieval'):
    stream = f'BT /F1 12 Tf 72 720 Td ({text}) Tj ET\n'.encode()
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'endstream',
    ]
    result = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f'{index} 0 obj\n'.encode() + body + b'\nendobj\n')
    xref = len(result)
    result.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:
        result.extend(f'{offset:010} 00000 n \n'.encode())
    result.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(result)


def docx_bytes(text='Knowledge from DOCX'):
    buffer = BytesIO()
    document = DocxFile()
    document.add_paragraph(text)
    document.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    return tmp_path


def upload(client, headers, content=None, name='study.pdf', course_id=None):
    return client.post('/api/v1/documents', headers=headers,
                       data={'course_id': course_id} if course_id is not None else {},
                       files={'file': (name, pdf_bytes() if content is None else content, 'application/octet-stream')})


@pytest.mark.parametrize('extension', ['.pdf', '.docx', '.pptx'])
def test_upload_download_and_delete_document(client, storage, extension):
    headers = auth(client)
    course = client.post('/api/v1/courses', headers=headers, json={'title': 'Study course'}).json()
    content = pdf_bytes() if extension == '.pdf' else office_bytes(extension)
    response = upload(client, headers, content, f'tài liệu{extension}', course['id'])
    assert response.status_code == 201, response.text
    document = response.json()
    assert document['course_id'] == course['id']
    assert document['original_name'] == f'tài liệu{extension}'
    assert document['size_bytes'] == len(content)
    assert document['media_type'] == MEDIA_TYPES[extension]
    assert 'storage_key' not in document
    assert len(list(storage.iterdir())) == 1
    document_url = f"/api/v1/documents/{document['id']}"
    download = client.get(f'{document_url}/download', headers=headers)
    assert download.status_code == 200, download.text
    assert download.content == content
    assert download.headers['content-type'] == MEDIA_TYPES[extension]
    assert download.headers['content-disposition'].startswith('attachment; filename*=utf-8')
    assert client.get('/api/v1/documents', params={'course_id': course['id']}, headers=headers).json() == [document]
    assert client.delete(document_url, headers=headers).status_code == 204
    assert client.get('/api/v1/documents', params={'course_id': course['id']}, headers=headers).json() == []
    assert list(storage.iterdir()) == []
    assert client.get(f'{document_url}/download', headers=headers).status_code == 404
    assert client.delete(document_url, headers=headers).status_code == 404
    assert client.get(f"/api/v1/courses/{course['id']}", headers=headers).status_code == 200


def test_list_documents_filters_course_and_preserves_global_list(client, storage):
    headers = auth(client)
    courses = [client.post('/api/v1/courses', headers=headers, json={'title': title}).json()
               for title in ['First', 'Second', 'Empty']]
    documents = [upload(client, headers, course_id=course['id']).json() for course in courses[:2]]
    unassigned = upload(client, headers).json()
    assert unassigned['course_id'] is None
    assert {item['id'] for item in client.get('/api/v1/documents', headers=headers).json()} == {
        item['id'] for item in [*documents, unassigned]
    }
    for course, document in zip(courses, documents):
        assert client.get('/api/v1/documents', params={'course_id': course['id']}, headers=headers).json() == [document]
    assert client.get('/api/v1/documents', params={'course_id': courses[2]['id']}, headers=headers).json() == []


def test_foreign_document_ids_and_courses_are_private(client, storage):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    course = client.post('/api/v1/courses', headers=owner, json={'title': 'Private'}).json()
    document = upload(client, owner, course_id=course['id']).json()
    document_url = f"/api/v1/documents/{document['id']}"
    assert client.get('/api/v1/documents', headers=other).json() == []
    assert client.get('/api/v1/documents', params={'course_id': course['id']}, headers=other).status_code == 404
    assert client.get(f'{document_url}/download', headers=other).status_code == 404
    assert client.get(f'{document_url}/chunks', headers=other).status_code == 404
    assert client.delete(document_url, headers=other).status_code == 404
    assert upload(client, other, course_id=course['id']).status_code == 404
    assert client.get('/api/v1/documents', headers=owner).json() == [document]
    assert client.get(f'{document_url}/download', headers=owner).content == pdf_bytes()
    assert len(list(storage.iterdir())) == 1


@pytest.mark.parametrize(('name', 'content', 'expected_text', 'page_number'), [
    ('knowledge.pdf', text_pdf_bytes(), 'Knowledge for retrieval', 1),
    ('knowledge.docx', docx_bytes(), 'Knowledge from DOCX', None),
], ids=['pdf', 'docx'])
def test_pdf_and_docx_are_extracted_into_owned_chunks(client, storage, name, content, expected_text, page_number):
    owner = auth(client, 'chunk-owner@example.com')
    other = auth(client, 'chunk-other@example.com')
    course = client.post('/api/v1/courses', headers=owner, json={'title': 'RAG source'}).json()
    document = upload(client, owner, content, name, course['id']).json()
    assert document['processing_status'] == 'ready'
    assert document['processing_error'] is None
    url = f"/api/v1/documents/{document['id']}/chunks"
    chunks = client.get(url, headers=owner).json()
    assert chunks
    assert expected_text in ' '.join(chunk['content'] for chunk in chunks)
    assert all(chunk['document_id'] == document['id'] for chunk in chunks)
    assert all(chunk['course_id'] == course['id'] for chunk in chunks)
    assert chunks[0]['page_number'] == page_number
    assert client.get(url, headers=other).status_code == 404
    assert client.delete(f"/api/v1/documents/{document['id']}", headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404


def test_empty_and_unsupported_documents_keep_original_file_with_clear_status(client, storage):
    headers = auth(client)
    empty = upload(client, headers, pdf_bytes(), 'empty-text.pdf').json()
    unsupported = upload(client, headers, office_bytes('.pptx'), 'slides.pptx').json()
    assert empty['processing_status'] == 'empty'
    assert unsupported['processing_status'] == 'unsupported'
    assert client.get(f"/api/v1/documents/{empty['id']}/chunks", headers=headers).json() == []
    assert client.get(f"/api/v1/documents/{unsupported['id']}/chunks", headers=headers).json() == []


@pytest.mark.parametrize(('method', 'path'), [
    ('get', '/api/v1/documents'),
    ('get', '/api/v1/documents?course_id=known-course'),
    ('get', '/api/v1/documents/known-document/download'),
    ('get', '/api/v1/documents/known-document/chunks'),
    ('delete', '/api/v1/documents/known-document'),
    ('post', '/api/v1/documents'),
])
def test_document_operations_require_authentication(client, storage, method, path):
    kwargs = {'files': {'file': ('study.pdf', pdf_bytes(), 'application/pdf')}} if method == 'post' else {}
    assert getattr(client, method)(path, **kwargs).status_code == 401
    assert list(storage.iterdir()) == []


def test_missing_documents_and_courses(client, storage):
    headers = auth(client)
    assert client.get('/api/v1/documents/missing/download', headers=headers).status_code == 404
    assert client.delete('/api/v1/documents/missing', headers=headers).status_code == 404
    assert client.get('/api/v1/documents', params={'course_id': 'missing'}, headers=headers).status_code == 404
    assert upload(client, headers, course_id='missing').status_code == 404
    assert list(storage.iterdir()) == []


@pytest.mark.parametrize(('name', 'content', 'status'), [
    ('bad.pdf', b'not PDF', 415),
    ('bad.docx', b'PK arbitrary bytes', 415),
    ('bad.pptx', b'PK arbitrary bytes', 415),
    ('wrong.docx', office_bytes('.pptx'), 415),
    ('wrong.pptx', office_bytes('.docx'), 415),
    ('bad.txt', b'plain text', 415),
    ('x' * 252 + '.pdf', b'%PDF-1.4', 415),
    ('empty.pdf', b'', 413),
])
def test_invalid_documents_do_not_create_records_or_files(client, storage, name, content, status):
    headers = auth(client)
    response = upload(client, headers, content, name)
    assert response.status_code == status, response.text
    assert client.get('/api/v1/documents', headers=headers).json() == []
    assert list(storage.iterdir()) == []


def test_office_archive_rejects_wrong_parts_malformed_xml_and_zip_bombs():
    for part, value in [
        ('unrelated.txt', 'ordinary ZIP'),
        ('word/document.xml', 'invalid XML'),
        ('word/document.xml', '<wrong/>'),
    ]:
        buffer = BytesIO()
        with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
            archive.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            archive.writestr(part, value)
        assert not valid_office_file(buffer.getvalue(), '.docx', 1024)
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('huge.xml', b'x' * (20 * 1024 + 1))
    assert not valid_office_file(buffer.getvalue(), '.docx', 1024)


def test_oversize_document_is_rejected(client, storage, monkeypatch):
    monkeypatch.setattr(get_settings(), 'max_upload_mb', 1)
    headers = auth(client)
    assert upload(client, headers, b'%PDF-' + b'x' * (1024 * 1024)).status_code == 413
    assert client.get('/api/v1/documents', headers=headers).json() == []
    assert list(storage.iterdir()) == []


def test_upload_read_failure_is_retryable(client, storage, monkeypatch):
    headers = auth(client)

    async def failed_read(self, size=-1):
        raise OSError('simulated read failure')

    monkeypatch.setattr(UploadFile, 'read', failed_read)
    assert upload(client, headers).status_code == 503
    assert client.get('/api/v1/documents', headers=headers).json() == []
    assert list(storage.iterdir()) == []


def test_partial_storage_write_failure_creates_no_document(client, storage, monkeypatch):
    headers = auth(client)
    write_bytes = Path.write_bytes

    def failed_write(path, content):
        write_bytes(path, content[:10])
        raise OSError('simulated storage failure')

    monkeypatch.setattr(Path, 'write_bytes', failed_write)
    assert upload(client, headers).status_code == 503
    assert client.get('/api/v1/documents', headers=headers).json() == []
    assert list(storage.iterdir()) == []


def test_upload_database_failure_removes_new_file(client, storage, monkeypatch):
    headers = auth(client)

    def failed_commit(self):
        raise SQLAlchemyError('simulated commit failure')

    monkeypatch.setattr(Session, 'commit', failed_commit)
    with pytest.raises(SQLAlchemyError):
        upload(client, headers)
    assert client.get('/api/v1/documents', headers=headers).json() == []
    assert list(storage.iterdir()) == []


@pytest.mark.parametrize('operation', ['read_bytes', 'unlink'])
def test_delete_storage_failure_preserves_document_and_file(client, storage, monkeypatch, operation):
    headers = auth(client)
    document = upload(client, headers).json()
    filepath = next(storage.iterdir())
    original = getattr(Path, operation)

    def failed_operation(path, *args, **kwargs):
        if path == filepath:
            raise OSError('simulated storage failure')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, operation, failed_operation)
    assert client.delete(f"/api/v1/documents/{document['id']}", headers=headers).status_code == 503
    assert client.get('/api/v1/documents', headers=headers).json() == [document]
    assert client.get(f"/api/v1/documents/{document['id']}/download", headers=headers).content == pdf_bytes()
    assert filepath.is_file()


def test_delete_database_failure_restores_file_and_document(client, storage, monkeypatch):
    headers = auth(client)
    document = upload(client, headers).json()

    def failed_commit(self):
        raise SQLAlchemyError('simulated commit failure')

    monkeypatch.setattr(Session, 'commit', failed_commit)
    with pytest.raises(SQLAlchemyError):
        client.delete(f"/api/v1/documents/{document['id']}", headers=headers)
    assert client.get('/api/v1/documents', headers=headers).json() == [document]
    assert client.get(f"/api/v1/documents/{document['id']}/download", headers=headers).content == pdf_bytes()
    assert len(list(storage.iterdir())) == 1


def test_missing_storage_file_returns_not_found_and_can_remove_stale_record(client, storage):
    headers = auth(client)
    document = upload(client, headers).json()
    next(storage.iterdir()).unlink()
    document_url = f"/api/v1/documents/{document['id']}"
    assert client.get(f'{document_url}/download', headers=headers).status_code == 404
    assert client.delete(document_url, headers=headers).status_code == 204
    assert client.get('/api/v1/documents', headers=headers).json() == []
