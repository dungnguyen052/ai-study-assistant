
def auth(client, email='student@example.com'):
    registered = client.post('/api/v1/auth/register', json={'email': email, 'full_name': 'Sinh viên Demo', 'password': 'strong-pass-123'})
    assert registered.status_code == 201, registered.text
    login = client.post('/api/v1/auth/login', json={'email': email, 'password': 'strong-pass-123'})
    assert login.status_code == 200
    return {'Authorization': f"Bearer {login.json()['access_token']}"}


def test_health(client):
    assert client.get('/api/v1/health').json() == {'status': 'ok', 'version': '0.1.0', 'ai_enabled': False}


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
