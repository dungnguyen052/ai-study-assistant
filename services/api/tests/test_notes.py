from datetime import datetime, timezone

import pytest
from test_foundation import auth

from app.schemas.contracts import NoteRead


def test_note_crud_and_course_assignment(client):
    headers = auth(client)
    assert client.get('/api/v1/notes', headers=headers).json() == []
    courses = [client.post('/api/v1/courses', json={'title': title}, headers=headers).json()
               for title in ['First course', 'Second course']]
    content = '  Preserve spacing\n\nStudy <plain text> & equations  '
    created = client.post('/api/v1/notes', headers=headers, json={
        'title': '  Lecture notes  ', 'content': content, 'course_id': courses[0]['id'],
    })
    assert created.status_code == 201, created.text
    note = created.json()
    assert note['title'] == 'Lecture notes'
    assert note['content'] == content
    assert note['course_id'] == courses[0]['id']
    assert 'owner_id' not in note
    assert client.get('/api/v1/notes', headers=headers).json() == [note]
    note_url = f"/api/v1/notes/{note['id']}"

    changed = client.patch(note_url, headers=headers, json={'title': '  Revised notes  ', 'content': 'New content'})
    assert changed.status_code == 200, changed.text
    updated = changed.json()
    assert updated['id'] == note['id']
    assert updated['title'] == 'Revised notes'
    assert updated['content'] == 'New content'
    assert updated['course_id'] == courses[0]['id']
    assert client.get('/api/v1/notes', headers=headers).json() == [updated]
    assert client.patch(note_url, headers=headers, json={}).json() == updated

    moved = client.patch(note_url, headers=headers, json={'course_id': courses[1]['id']})
    assert moved.status_code == 200, moved.text
    assert moved.json()['course_id'] == courses[1]['id']
    detached = client.patch(note_url, headers=headers, json={'course_id': None, 'content': ''})
    assert detached.status_code == 200, detached.text
    assert detached.json()['course_id'] is None
    assert detached.json()['title'] == updated['title']
    assert detached.json()['content'] == ''
    assert client.get('/api/v1/notes', params={'unassigned': True}, headers=headers).json() == [detached.json()]

    assert client.delete(note_url, headers=headers).status_code == 204
    assert client.get('/api/v1/notes', headers=headers).json() == []
    assert client.delete(note_url, headers=headers).status_code == 404
    assert client.patch(note_url, headers=headers, json={'title': 'Deleted'}).status_code == 404
    assert len(client.get('/api/v1/courses', headers=headers).json()) == 2


def test_list_notes_filters_course_and_unassigned_without_changing_global_list(client):
    headers = auth(client)
    courses = [client.post('/api/v1/courses', json={'title': title}, headers=headers).json()
               for title in ['First', 'Second', 'Empty']]
    notes = [client.post('/api/v1/notes', json={'title': 'Course note', 'course_id': course['id']}, headers=headers).json()
             for course in courses[:2]]
    unassigned = client.post('/api/v1/notes', json={'title': 'Personal note'}, headers=headers).json()
    assert unassigned['course_id'] is None
    assert unassigned['content'] == ''
    all_ids = {item['id'] for item in [*notes, unassigned]}
    assert {item['id'] for item in client.get('/api/v1/notes', headers=headers).json()} == all_ids
    assert {item['id'] for item in client.get('/api/v1/notes', params={'unassigned': False}, headers=headers).json()} == all_ids
    for course, note in zip(courses, notes):
        assert client.get('/api/v1/notes', params={'course_id': course['id']}, headers=headers).json() == [note]
    assert client.get('/api/v1/notes', params={'course_id': courses[2]['id']}, headers=headers).json() == []
    assert client.get('/api/v1/notes', params={'unassigned': True}, headers=headers).json() == [unassigned]
    assert client.get('/api/v1/notes', params={'course_id': courses[0]['id'], 'unassigned': True}, headers=headers).status_code == 422
    assert client.get('/api/v1/notes', params={'unassigned': 'invalid'}, headers=headers).status_code == 422


@pytest.mark.parametrize('payload', [
    {'title': ''},
    {'title': ' \t\n\u00a0 '},
    {'title': 'x' * 161},
    {'title': 123},
    {'title': None},
    {'title': 'Valid', 'content': 'x' * 100001},
    {'title': 'Valid', 'content': 123},
    {'title': 'Valid', 'content': None},
    {'title': 'Valid', 'course_id': 123},
])
@pytest.mark.parametrize('method', ['post', 'patch'])
def test_invalid_note_payload_preserves_saved_data(client, payload, method):
    headers = auth(client)
    original = client.post('/api/v1/notes', headers=headers, json={'title': 'Original', 'content': 'Keep my work'}).json()
    url = '/api/v1/notes' if method == 'post' else f"/api/v1/notes/{original['id']}"
    response = getattr(client, method)(url, headers=headers, json=payload)
    assert response.status_code == 422, response.text
    assert client.get('/api/v1/notes', headers=headers).json() == [original]


def test_note_accepts_length_limits_and_preserves_content_whitespace(client):
    headers = auth(client)
    payload = {'title': '  ' + 'x' * 160 + '  ', 'content': ' ' + 'y' * 99998 + '\n'}
    created = client.post('/api/v1/notes', headers=headers, json=payload)
    assert created.status_code == 201, created.text
    assert created.json()['title'] == 'x' * 160
    assert created.json()['content'] == payload['content']
    updated = client.patch(f"/api/v1/notes/{created.json()['id']}", headers=headers, json=payload)
    assert updated.status_code == 200, updated.text
    assert updated.json()['title'] == 'x' * 160
    assert updated.json()['content'] == payload['content']


def test_foreign_notes_and_courses_are_private(client):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    course = client.post('/api/v1/courses', headers=owner, json={'title': 'Private course'}).json()
    note = client.post('/api/v1/notes', headers=owner, json={
        'title': 'Private note', 'content': 'Private contents', 'course_id': course['id'],
    }).json()
    other_note = client.post('/api/v1/notes', headers=other, json={'title': 'Other note'}).json()
    note_url = f"/api/v1/notes/{note['id']}"
    assert client.get('/api/v1/notes', headers=other).json() == [other_note]
    assert client.get('/api/v1/notes', params={'unassigned': True}, headers=other).json() == [other_note]
    assert client.get('/api/v1/notes', params={'course_id': course['id']}, headers=other).status_code == 404
    assert client.patch(note_url, headers=other, json={'title': 'Cannot edit'}).status_code == 404
    assert client.delete(note_url, headers=other).status_code == 404
    assert client.post('/api/v1/notes', headers=other, json={'title': 'Cannot link', 'course_id': course['id']}).status_code == 404
    changed = client.patch(f"/api/v1/notes/{other_note['id']}", headers=other, json={
        'course_id': course['id'], 'title': 'Cannot link', 'content': 'Must not be saved',
    })
    assert changed.status_code == 404, changed.text
    assert client.get('/api/v1/notes', headers=owner).json() == [note]
    assert client.get('/api/v1/notes', headers=other).json() == [other_note]


def test_missing_course_does_not_create_or_change_note(client):
    headers = auth(client)
    note = client.post('/api/v1/notes', headers=headers, json={'title': 'Original', 'content': 'Keep'}).json()
    assert client.get('/api/v1/notes', params={'course_id': 'missing-course'}, headers=headers).status_code == 404
    assert client.post('/api/v1/notes', headers=headers, json={'title': 'New', 'course_id': 'missing-course'}).status_code == 404
    response = client.patch(f"/api/v1/notes/{note['id']}", headers=headers, json={
        'title': 'Must not change', 'content': 'Must not change', 'course_id': 'missing-course',
    })
    assert response.status_code == 404, response.text
    assert client.get('/api/v1/notes', headers=headers).json() == [note]


@pytest.mark.parametrize('method', ['patch', 'delete'])
def test_missing_note_is_not_found(client, method):
    headers = auth(client)
    kwargs = {'json': {'title': 'Cannot edit'}} if method == 'patch' else {}
    assert getattr(client, method)('/api/v1/notes/missing-note', headers=headers, **kwargs).status_code == 404


@pytest.mark.parametrize(('method', 'path', 'payload'), [
    ('get', '/api/v1/notes', None),
    ('get', '/api/v1/notes?course_id=known-course', None),
    ('get', '/api/v1/notes?unassigned=true', None),
    ('post', '/api/v1/notes', {'title': 'Unauthorized'}),
    ('patch', '/api/v1/notes/known-note', {'title': 'Unauthorized'}),
    ('delete', '/api/v1/notes/known-note', None),
])
def test_note_operations_require_authentication(client, method, path, payload):
    kwargs = {'json': payload} if payload is not None else {}
    assert getattr(client, method)(path, **kwargs).status_code == 401


def test_existing_note_read_does_not_apply_write_normalization():
    note = NoteRead(id='existing-note', title='  ', content='  Existing content\n', updated_at=datetime.now(timezone.utc))
    assert note.title == '  '
    assert note.content == '  Existing content\n'
