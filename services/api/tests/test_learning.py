import pytest
from test_foundation import auth

from app.core.config import get_settings

URL = '/api/v1/learning/last-opened'


def create_note(client, headers, title='Ghi chú', course_id=None):
    response = client.post('/api/v1/notes', json={'title': title, 'course_id': course_id}, headers=headers)
    assert response.status_code == 201
    return response.json()


def create_document(client, headers, course_id=None):
    response = client.post(
        '/api/v1/documents', headers=headers,
        data={'course_id': course_id} if course_id is not None else None,
        files={'file': ('bai-giang.pdf', b'%PDF-1.4\n%test', 'application/pdf')},
    )
    assert response.status_code == 201
    return response.json()


def opened(item, kind):
    return {'kind': kind, 'content_id': item['id']}


def test_history_requires_authentication_and_new_account_starts_empty(client):
    content = {'kind': 'note', 'content_id': 'unknown'}
    assert client.get(URL).status_code == 401
    assert client.put(URL, json=content).status_code == 401
    headers = auth(client)
    response = client.get(URL, headers=headers)
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    assert response.json() is None
    assert client.put(URL, json={**content, 'kind': 'course'}, headers=headers).status_code == 422


def test_last_opened_is_live_and_kept_across_sessions(client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    headers = auth(client)
    course = client.post('/api/v1/courses', json={'title': 'Giải thuật'}, headers=headers).json()
    note = create_note(client, headers, course_id=course['id'])
    document = create_document(client, headers, course_id=course['id'])
    assert client.get(URL, headers=headers).json() is None
    assert client.put(URL, json=opened(document, 'document'), headers=headers).status_code == 204
    assert client.get(URL, headers=headers).json() == {
        **opened(document, 'document'), 'title': document['original_name'], 'course_id': course['id'], 'course_title': 'Giải thuật',
    }

    assert client.put(URL, json=opened(note, 'note'), headers=headers).status_code == 204
    assert client.put(URL, json=opened(note, 'note'), headers=headers).status_code == 204
    assert client.patch(f"/api/v1/notes/{note['id']}", json={'title': 'Ghi chú đã sửa'}, headers=headers).status_code == 200

    # Opening content in a new session retrieves the same row for this account.
    login = client.post('/api/v1/auth/login', json={'email': 'student@example.com', 'password': 'strong-pass-123'})
    assert login.status_code == 200
    new_headers = {'Authorization': f"Bearer {login.json()['access_token']}"}
    assert client.get(URL, headers=new_headers).json() == {
        **opened(note, 'note'), 'title': 'Ghi chú đã sửa', 'course_id': course['id'], 'course_title': 'Giải thuật',
    }
    assert client.delete(f"/api/v1/courses/{course['id']}", headers=new_headers).status_code == 204
    assert client.get(URL, headers=new_headers).json() == {
        **opened(note, 'note'), 'title': 'Ghi chú đã sửa', 'course_id': None, 'course_title': None,
    }


@pytest.mark.parametrize(('kind', 'collection'), [('note', 'notes'), ('document', 'documents')])
def test_history_rejects_foreign_content_and_is_removed_on_delete(client, tmp_path, monkeypatch, kind, collection):
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    item = create_note(client, owner) if kind == 'note' else create_document(client, owner)
    other_note = create_note(client, other)
    record = opened(item, kind)

    assert client.put(URL, json=record, headers=owner).status_code == 204
    assert client.get(URL, headers=other).json() is None
    assert client.put(URL, json=opened(other_note, 'note'), headers=other).status_code == 204
    assert client.put(URL, json=record, headers=other).status_code == 404
    assert client.get(URL, headers=other).json()['content_id'] == other_note['id']
    assert client.get(URL, headers=owner).json()['content_id'] == item['id']

    assert client.delete(f"/api/v1/{collection}/{item['id']}", headers=owner).status_code == 204
    assert client.put(URL, json=record, headers=owner).status_code == 404
    assert client.get(URL, headers=owner).json() is None
    assert client.get(URL, headers=other).json()['content_id'] == other_note['id']


def test_missing_stored_file_does_not_produce_a_resume_link(client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), 'upload_dir', str(tmp_path))
    headers = auth(client)
    document = create_document(client, headers)
    assert client.put(URL, json=opened(document, 'document'), headers=headers).status_code == 204
    assert client.get(URL, headers=headers).json()['content_id'] == document['id']
    (stored_file,) = tmp_path.iterdir()
    stored_file.unlink()

    assert client.get(URL, headers=headers).json() is None
