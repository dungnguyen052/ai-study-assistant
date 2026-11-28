import pytest
from test_foundation import auth

URL = '/api/v1/study-tasks'


def create_task(client, headers, **data):
    response = client.post(URL, headers=headers, json=data)
    assert response.status_code == 201
    return response.json()


def create_course(client, headers, title):
    response = client.post('/api/v1/courses', headers=headers, json={'title': title})
    assert response.status_code == 201
    return response.json()['id']


def list_tasks(client, headers, **params):
    response = client.get(URL, headers=headers, params=params)
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    return response.json()


def test_study_task_lifecycle_and_optional_fields(client):
    headers = auth(client)
    first_course = create_course(client, headers, 'Giải thuật')
    second_course = create_course(client, headers, 'Mạng máy tính')
    task = create_task(client, headers, title='  Đọc chương 1  ', course_id=first_course, deadline='2028-02-29')
    assert task['title'] == 'Đọc chương 1'
    assert task['course_id'] == first_course
    assert task['deadline'] == '2028-02-29'
    assert task['completed'] is False
    assert task['created_at'] and task['updated_at']
    assert 'owner_id' not in task
    item_url = f"{URL}/{task['id']}"
    assert client.get(item_url, headers=headers).json() == task

    response = client.patch(item_url, headers=headers, json={'title': 'Chương 2', 'course_id': second_course, 'completed': True})
    assert response.status_code == 200
    done = response.json()
    assert done['title'] == 'Chương 2'
    assert done['course_id'] == second_course
    assert done['deadline'] == task['deadline']
    assert done['created_at'] == task['created_at']
    assert done['updated_at'] > task['updated_at']
    assert done['completed'] is True
    assert list_tasks(client, headers)['items'] == []
    assert list_tasks(client, headers, completed=True)['items'] == [done]

    response = client.patch(item_url, headers=headers, json={'course_id': None, 'deadline': None, 'completed': False})
    assert response.status_code == 200
    pending = response.json()
    assert pending['completed'] is False
    assert pending['course_id'] is None
    assert pending['deadline'] is None
    assert pending['title'] == 'Chương 2'
    assert list_tasks(client, headers)['items'] == [pending]
    assert list_tasks(client, headers, completed=True)['items'] == []
    assert client.delete(item_url, headers=headers).status_code == 204
    assert client.get(item_url, headers=headers).status_code == 404
    assert client.delete(item_url, headers=headers).status_code == 404


def test_task_order_pagination_and_today_summary_across_pages(client):
    headers = auth(client)
    course_id = create_course(client, headers, 'Giải thuật')
    other_course_id = create_course(client, headers, 'Đồ họa')
    today = '2026-11-25'
    undated = create_task(client, headers, title='Không hạn')
    future = create_task(client, headers, title='Sắp đến', deadline='2026-11-27')
    overdue = create_task(client, headers, title='Quá hạn', deadline='2026-11-21', course_id=other_course_id)
    today_task = create_task(client, headers, title='Hôm nay', deadline=today, course_id=course_id)
    done = create_task(client, headers, title='Đã xong', deadline=today, course_id=other_course_id)
    done = client.patch(f"{URL}/{done['id']}", headers=headers, json={'completed': True}).json()

    assert list_tasks(client, headers, limit=1, today=today) == {
        'items': [overdue], 'has_more': True, 'has_due_today': True,
    }
    assert list_tasks(client, headers, limit=2, offset=1, today=today) == {
        'items': [today_task, future], 'has_more': True, 'has_due_today': True,
    }
    assert list_tasks(client, headers, limit=2, offset=3) == {
        'items': [undated], 'has_more': False, 'has_due_today': None,
    }
    assert list_tasks(client, headers, course_id=course_id, today=today) == {
        'items': [today_task], 'has_more': False, 'has_due_today': True,
    }
    assert list_tasks(client, headers, course_id=other_course_id, today=today) == {
        'items': [overdue], 'has_more': False, 'has_due_today': False,
    }
    assert list_tasks(client, headers, completed=True, today=today) == {
        'items': [done], 'has_more': False, 'has_due_today': None,
    }


def test_course_deletion_preserves_task_and_clears_association(client):
    headers = auth(client)
    course_id = create_course(client, headers, 'Giải thuật')
    task = create_task(client, headers, title='Bài tập', course_id=course_id, deadline='2026-11-25')

    assert client.delete(f'/api/v1/courses/{course_id}', headers=headers).status_code == 204
    assert list_tasks(client, headers)['items'] == [{**task, 'course_id': None}]
    assert client.get(URL, headers=headers, params={'course_id': course_id}).status_code == 404


def test_tasks_and_course_assignments_are_private_to_each_account(client):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    course_id = create_course(client, owner, 'Giải thuật')
    task = create_task(client, owner, title='Cá nhân', course_id=course_id, deadline='2026-11-25')
    other_task = create_task(client, other, title='Nhiệm vụ khác')
    private_url = f"{URL}/{task['id']}"
    other_url = f"{URL}/{other_task['id']}"

    assert list_tasks(client, other, today='2026-11-25') == {
        'items': [other_task], 'has_more': False, 'has_due_today': False,
    }
    assert client.get(URL, headers=other, params={'course_id': course_id}).status_code == 404
    assert client.get(private_url, headers=other).status_code == 404
    assert client.patch(private_url, headers=other, json={'completed': True}).status_code == 404
    assert client.delete(private_url, headers=other).status_code == 404
    assert client.post(URL, headers=other, json={'title': 'Sai môn', 'course_id': course_id}).status_code == 404
    assert client.patch(other_url, headers=other, json={'course_id': course_id}).status_code == 404
    assert client.get(other_url, headers=other).json() == other_task
    assert client.get(private_url, headers=owner).json() == task


def test_study_task_endpoints_require_authentication(client):
    assert client.get(URL).status_code == 401
    assert client.post(URL, json={'title': 'Chưa đăng nhập'}).status_code == 401
    assert client.get(f'{URL}/unknown').status_code == 401
    assert client.patch(f'{URL}/unknown', json={'completed': True}).status_code == 401
    assert client.delete(f'{URL}/unknown').status_code == 401


@pytest.mark.parametrize('payload', [
    {'title': ' \t\n\u00a0 '},
    {'title': None},
    {'title': 'x' * 161},
    {'deadline': '2026-02-29'},
    {'deadline': '2026-1-05'},
    {'deadline': '2026-11-25T00:00:00Z'},
    {'deadline': 1795564800},
    {'course_id': ''},
    {'owner_id': 'supplied-by-client'},
])
def test_invalid_study_task_fields_do_not_modify_data(client, payload):
    headers = auth(client)
    task = create_task(client, headers, title='Giữ dữ liệu')
    item_url = f"{URL}/{task['id']}"

    assert client.post(URL, headers=headers, json={'title': 'Hợp lệ', **payload}).status_code == 422
    assert client.patch(item_url, headers=headers, json=payload).status_code == 422
    assert client.get(item_url, headers=headers).json() == task


def test_invalid_study_task_completion_and_query_parameters(client):
    headers = auth(client)
    task = create_task(client, headers, title='Giữ trạng thái')
    item_url = f"{URL}/{task['id']}"

    for completed in (None, 'true', 1):
        assert client.patch(item_url, headers=headers, json={'completed': completed}).status_code == 422
    for params in ({'limit': 0}, {'limit': 101}, {'offset': -1}, {'today': '2026-11-25T00:00:00Z'}, {'today': '2026-11-31'}):
        assert client.get(URL, headers=headers, params=params).status_code == 422
    assert client.get(item_url, headers=headers).json() == task
