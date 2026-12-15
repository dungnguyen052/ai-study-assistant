
import pytest


def auth(client, email='student@example.com'):
    registered = client.post('/api/v1/auth/register', json={'email': email, 'full_name': 'Sinh viên Demo', 'password': 'strong-pass-123'})
    assert registered.status_code == 201, registered.text
    login = client.post('/api/v1/auth/login', json={'email': email, 'password': 'strong-pass-123'})
    assert login.status_code == 200
    return {'Authorization': f"Bearer {login.json()['access_token']}"}


def test_health(client):
    assert client.get('/api/v1/health').json() == {'status': 'ok', 'version': '0.1.0', 'ai_enabled': False,
                                                     'vision_enabled': False}


def test_auth_and_courses(client):
    assert client.get('/api/v1/courses').status_code == 401
    headers = auth(client)
    assert client.get('/api/v1/users/me', headers=headers).json()['full_name'] == 'Sinh viên Demo'
    created = client.post('/api/v1/courses', json={'title': 'Giải thuật', 'subject': 'CNTT'}, headers=headers)
    assert created.status_code == 201
    course_id = created.json()['id']
    assert len(client.get('/api/v1/courses', headers=headers).json()) == 1
    assert client.patch(f'/api/v1/courses/{course_id}', json={'title': 'Giải thuật nâng cao'}, headers=headers).json()['title'] == 'Giải thuật nâng cao'
    assert client.post('/api/v1/auth/register', json={'email': 'student@example.com', 'full_name': 'Test', 'password': 'new-password'}).status_code == 409


def test_user_data_isolation(client):
    one = auth(client, 'one@example.com')
    course = client.post('/api/v1/courses', json={'title': 'Private'}, headers=one).json()
    note = client.post('/api/v1/notes', json={'title': 'Private note', 'content': 'My secret', 'course_id': course['id']}, headers=one).json()
    two = auth(client, 'two@example.com')
    assert client.get(f"/api/v1/courses/{course['id']}", headers=two).status_code == 404
    assert client.patch(f"/api/v1/notes/{note['id']}", json={'title': 'Edited'}, headers=two).status_code == 404
    assert client.get('/api/v1/notes', headers=two).json() == []
    assert client.post('/api/v1/notes', json={'title': 'Cannot hijack', 'course_id': course['id']}, headers=two).status_code == 404


def test_documents_require_auth_and_validate_file(client, tmp_path, monkeypatch):
    headers = auth(client)
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    bad = client.post('/api/v1/documents', headers=headers, files={'file': ('bad.pdf', b'not pdf', 'application/pdf')})
    assert bad.status_code == 415
    good = client.post('/api/v1/documents', headers=headers, files={'file': ('sample.pdf', b'%PDF-1.4\n%demo', 'application/pdf')})
    assert good.status_code == 201, good.text
    document_id = good.json()['id']
    assert client.get(f'/api/v1/documents/{document_id}/download').status_code == 401
    assert client.get(f'/api/v1/documents/{document_id}/download', headers=headers).status_code == 200


def test_course_crud(client):
    headers = auth(client)
    assert client.get('/api/v1/courses', headers=headers).json() == []
    created = client.post('/api/v1/courses', json={'title': '  Mathematics  '}, headers=headers)
    assert created.status_code == 201, created.text
    course = created.json()
    course_url = f"/api/v1/courses/{course['id']}"
    assert course['title'] == 'Mathematics'
    assert course['subject'] == 'Cá nhân'
    assert course['description'] == ''
    assert client.get(course_url, headers=headers).json() == course
    assert client.get('/api/v1/courses', headers=headers).json() == [course]

    updated = client.patch(course_url, json={
        'title': '  Advanced Mathematics  ', 'subject': '  Science  ', 'description': 'Study plan',
    }, headers=headers)
    assert updated.status_code == 200, updated.text
    changed_course = updated.json()
    assert changed_course == {**course, 'title': 'Advanced Mathematics', 'subject': 'Science', 'description': 'Study plan'}
    assert client.get(course_url, headers=headers).json() == changed_course
    assert client.get('/api/v1/courses', headers=headers).json() == [changed_course]

    # Explicit nulls and omitted fields keep their existing PATCH semantics.
    unchanged = client.patch(course_url, json={'title': None, 'subject': None, 'description': None}, headers=headers)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json() == changed_course
    assert client.delete(course_url, headers=headers).status_code == 204
    assert client.get(course_url, headers=headers).status_code == 404
    assert client.get('/api/v1/courses', headers=headers).json() == []


@pytest.mark.parametrize('payload', [
    {'title': ''},
    {'title': ' \t\n\u00a0 '},
    {'title': 'x' * 121},
    {'title': 123},
    {'title': 'Valid', 'subject': ''},
    {'title': 'Valid', 'subject': ' \t\n '},
    {'title': 'Valid', 'subject': 'x' * 121},
    {'title': 'Valid', 'description': 'x' * 2001},
])
@pytest.mark.parametrize('method', ['post', 'patch'])
def test_invalid_course_data_preserves_stored_values(client, method, payload):
    headers = auth(client)
    existing = client.post('/api/v1/courses', json={'title': 'Original', 'subject': 'Science', 'description': 'Keep me'}, headers=headers).json()
    course_url = f"/api/v1/courses/{existing['id']}"
    response = getattr(client, method)('/api/v1/courses' if method == 'post' else course_url, json=payload, headers=headers)
    assert response.status_code == 422, response.text
    assert client.get('/api/v1/courses', headers=headers).json() == [existing]
    assert client.get(course_url, headers=headers).json() == existing


def test_course_accepts_length_limits(client):
    headers = auth(client)
    payload = {'title': 'x' * 120, 'subject': 'y' * 120, 'description': 'z' * 2000}
    created = client.post('/api/v1/courses', json=payload, headers=headers)
    assert created.status_code == 201, created.text
    response = client.patch(f"/api/v1/courses/{created.json()['id']}", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    assert {key: response.json()[key] for key in payload} == payload


@pytest.mark.parametrize('method', ['get', 'patch', 'delete'])
def test_unknown_course_is_not_found(client, method):
    headers = auth(client)
    kwargs = {'json': {'title': 'Cannot change'}} if method == 'patch' else {}
    response = getattr(client, method)('/api/v1/courses/missing-course', headers=headers, **kwargs)
    assert response.status_code == 404, response.text


@pytest.mark.parametrize('method', ['get', 'patch', 'delete'])
def test_courses_are_private(client, method):
    owner_headers = auth(client, 'owner@example.com')
    other_headers = auth(client, 'other@example.com')
    course = client.post('/api/v1/courses', json={'title': 'Private course'}, headers=owner_headers).json()
    course_url = f"/api/v1/courses/{course['id']}"
    kwargs = {'json': {'title': 'Cannot change'}} if method == 'patch' else {}
    response = getattr(client, method)(course_url, headers=other_headers, **kwargs)
    assert response.status_code == 404, response.text
    assert client.get('/api/v1/courses', headers=other_headers).json() == []
    assert client.get(course_url, headers=owner_headers).json() == course


@pytest.mark.parametrize(('method', 'path', 'payload'), [
    ('get', '/api/v1/courses', None),
    ('get', '/api/v1/courses/missing-course', None),
    ('post', '/api/v1/courses', {'title': 'Unauthorized'}),
    ('patch', '/api/v1/courses/missing-course', {'title': 'Unauthorized'}),
    ('delete', '/api/v1/courses/missing-course', None),
])
def test_all_course_operations_require_authentication(client, method, path, payload):
    kwargs = {'json': payload} if payload is not None else {}
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 401, response.text


def test_course_delete_preserves_documents_files_and_notes(client, tmp_path, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    headers = auth(client)
    other_headers = auth(client, 'other@example.com')
    course = client.post('/api/v1/courses', json={'title': 'Delete only course'}, headers=headers).json()
    course_url = f"/api/v1/courses/{course['id']}"
    note_response = client.post('/api/v1/notes', json={
        'title': 'Keep note', 'content': 'Preserve this content', 'course_id': course['id'],
    }, headers=headers)
    assert note_response.status_code == 201, note_response.text
    note = note_response.json()
    file_bytes = b'%PDF-1.4\n%keep file'
    document_response = client.post('/api/v1/documents', data={'course_id': course['id']}, headers=headers,
                                    files={'file': ('keep.pdf', file_bytes, 'application/pdf')})
    assert document_response.status_code == 201, document_response.text
    document = document_response.json()

    assert client.delete(course_url, headers=other_headers).status_code == 404
    assert client.get('/api/v1/notes', headers=headers).json() == [note]
    assert client.get('/api/v1/documents', headers=headers).json() == [document]
    assert client.delete(course_url, headers=headers).status_code == 204
    assert client.get('/api/v1/notes', headers=headers).json() == [{**note, 'course_id': None}]
    assert client.get('/api/v1/documents', headers=headers).json() == [{**document, 'course_id': None}]
    download = client.get(f"/api/v1/documents/{document['id']}/download", headers=headers)
    assert download.status_code == 200
    assert download.content == file_bytes
    assert client.delete(course_url, headers=headers).status_code == 404
    assert client.post('/api/v1/notes', json={'title': 'No dangling link', 'course_id': course['id']}, headers=headers).status_code == 404


def test_existing_course_read_does_not_apply_write_normalization():
    from datetime import datetime, timezone
    from app.schemas.contracts import CourseRead
    # Courses saved before validation was tightened must remain accessible.
    course = CourseRead(id='existing-course', title='  ', subject='', created_at=datetime.now(timezone.utc))
    assert course.title == '  '
    assert course.subject == ''
