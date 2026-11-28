import pytest
from test_foundation import auth

ROOT = '/api/v1/practice'
QUIZZES = f'{ROOT}/quizzes'
ATTEMPTS = f'{ROOT}/attempts'
QUESTION = {'prompt': ' TCP là gì? ', 'options': [' Một giao thức ', 'Một trình duyệt'], 'correct_option_index': 0,
            'explanation': ' TCP là giao thức truyền tải. '}


def course(client, headers, title='Mạng máy tính'):
    response = client.post('/api/v1/courses', json={'title': title}, headers=headers)
    assert response.status_code == 201
    return response.json()


def quiz(client, headers, course_id, title=' Ôn tập TCP '):
    response = client.post(QUIZZES, json={'title': title, 'course_id': course_id}, headers=headers)
    assert response.status_code == 201
    return response.json()


def question(client, headers, quiz_id, **changes):
    response = client.post(f'{QUIZZES}/{quiz_id}/questions', json={**QUESTION, **changes}, headers=headers)
    assert response.status_code == 201
    return response.json()


def start(client, headers, quiz_id):
    response = client.post(f'{QUIZZES}/{quiz_id}/attempts', headers=headers)
    assert response.status_code == 201
    return response.json()


def submit(client, headers, attempt_id, selections):
    answers = [{'question_id': question_id, 'option_id': option_id} for question_id, option_id in selections]
    return client.post(f'{ATTEMPTS}/{attempt_id}/submit', json={'answers': answers}, headers=headers)


def test_quiz_and_question_crud_with_course_scoping(client):
    headers = auth(client)
    first_course = course(client, headers)
    second_course = course(client, headers, 'Giải thuật')
    item = quiz(client, headers, first_course['id'])
    path = f"{QUIZZES}/{item['id']}"
    assert item['title'] == 'Ôn tập TCP'
    assert item['course_title'] == first_course['title']
    assert item['question_count'] == 0
    assert client.get(path, headers=headers).json() == {**item, 'questions': []}
    assert client.post(f'{path}/attempts', headers=headers).status_code == 409

    original = question(client, headers, item['id'])
    assert original['prompt'] == 'TCP là gì?'
    assert [option['text'] for option in original['options']] == ['Một giao thức', 'Một trình duyệt']
    assert original['correct_option_id'] == original['options'][0]['id']
    assert original['explanation'] == 'TCP là giao thức truyền tải.'
    detail = client.get(path, headers=headers).json()
    assert (detail['questions'], detail['question_count']) == ([original], 1)

    updated = client.patch(path, json={'title': 'Ôn cuối kỳ', 'course_id': second_course['id']}, headers=headers)
    assert updated.status_code == 200
    assert updated.json()['title'] == 'Ôn cuối kỳ'
    assert updated.json()['course_title'] == second_course['title']
    assert client.get(QUIZZES, params={'course_id': first_course['id']}, headers=headers).json() == {'items': [], 'has_more': False}
    assert client.get(QUIZZES, params={'course_id': second_course['id']}, headers=headers).json()['items'] == [updated.json()]

    question_path = f"{path}/questions/{original['id']}"
    edited = client.patch(question_path, json={**QUESTION, 'correct_option_index': 1, 'explanation': '  '}, headers=headers)
    assert edited.status_code == 200
    changed = edited.json()
    assert changed['id'] == original['id']
    assert changed['correct_option_id'] == changed['options'][1]['id']
    assert changed['explanation'] is None
    assert client.delete(question_path, headers=headers).status_code == 204
    assert client.get(path, headers=headers).json()['question_count'] == 0

    assert client.delete(f"/api/v1/courses/{second_course['id']}", headers=headers).status_code == 204
    detail = client.get(path, headers=headers).json()
    assert detail['course_id'] is None and detail['course_title'] is None
    assert client.delete(path, headers=headers).status_code == 204
    assert client.get(path, headers=headers).status_code == 404


@pytest.mark.parametrize('invalid', [
    {'prompt': '  '},
    {'options': ['Một lựa chọn']},
    {'options': ['Một', 'Hai', 'Ba', 'Bốn', 'Năm', 'Sáu', 'Bảy']},
    {'options': ['Một', '  ']},
    {'options': [' HỌC ', 'ho\u0323c']},
    {'correct_option_index': 2},
    {'correct_option_index': True},
    {'explanation': 'x' * 3001},
])
def test_invalid_questions_are_rejected_without_mutating_quiz(client, invalid):
    headers = auth(client)
    parent = quiz(client, headers, course(client, headers)['id'])
    stored = question(client, headers, parent['id'])
    base = f"{QUIZZES}/{parent['id']}/questions"
    assert client.post(base, json={**QUESTION, **invalid}, headers=headers).status_code == 422
    assert client.patch(f"{base}/{stored['id']}", json={**QUESTION, **invalid}, headers=headers).status_code == 422
    assert client.get(f"{QUIZZES}/{parent['id']}", headers=headers).json()['questions'] == [stored]


def test_attempt_uses_snapshot_and_authoritative_grading(client):
    headers = auth(client)
    linked = course(client, headers)
    parent = quiz(client, headers, linked['id'])
    quiz_path = f"{QUIZZES}/{parent['id']}"
    first, second, third = [question(client, headers, parent['id'], prompt=f'Câu {number}') for number in range(1, 4)]
    attempt = start(client, headers, parent['id'])
    expected_question_fields = {'id', 'prompt', 'options'}
    assert all(set(item) == expected_question_fields for item in attempt['questions'])
    assert all(set(option) == {'id', 'text'} for item in attempt['questions'] for option in item['options'])
    assert client.get(ATTEMPTS, headers=headers).json() == {'items': [], 'has_more': False}
    result_path = f"{ATTEMPTS}/{attempt['id']}"
    assert client.get(result_path, headers=headers).status_code == 404

    assert client.patch(f"{quiz_path}/questions/{first['id']}", json={**QUESTION, 'prompt': 'Câu sửa'}, headers=headers).status_code == 200
    assert client.delete(f"{quiz_path}/questions/{second['id']}", headers=headers).status_code == 204
    assert client.patch(quiz_path, json={'title': 'Tên mới'}, headers=headers).status_code == 200
    assert client.patch(f"/api/v1/courses/{linked['id']}", json={'title': 'Môn đổi tên'}, headers=headers).status_code == 200

    response = submit(client, headers, attempt['id'], [(first['id'], first['correct_option_id']), (third['id'], third['options'][1]['id'])])
    assert response.status_code == 200
    result = response.json()
    assert (result['correct_count'], result['blank_count'], result['question_count'], result['score']) == (1, 1, 3, 33.33)
    assert result['quiz_title'] == parent['title']
    assert result['course_title'] == linked['title']
    assert result['started_at'] == attempt['started_at']
    assert result['submitted_at'] >= result['started_at']
    assert result['questions'] == [
        {**first, 'selected_option_id': first['correct_option_id'], 'is_correct': True},
        {**second, 'selected_option_id': None, 'is_correct': False},
        {**third, 'selected_option_id': third['options'][1]['id'], 'is_correct': False},
    ]
    assert submit(client, headers, attempt['id'], [(second['id'], second['correct_option_id'])]).json() == result
    assert client.delete(result_path, headers=headers).status_code == 409
    assert client.get(result_path, headers=headers).json() == result
    summary = {key: value for key, value in result.items() if key != 'questions'}
    assert client.get(ATTEMPTS, headers=headers).json() == {'items': [summary], 'has_more': False}

    assert client.delete(f"/api/v1/courses/{linked['id']}", headers=headers).status_code == 204
    assert client.get(result_path, headers=headers).json() == result
    assert client.delete(quiz_path, headers=headers).status_code == 204
    assert client.get(result_path, headers=headers).json() == {**result, 'quiz_id': None}
    assert client.get(ATTEMPTS, headers=headers).json() == {'items': [{**summary, 'quiz_id': None}], 'has_more': False}


def test_answer_validation_and_pending_abandonment(client):
    headers = auth(client)
    parent = quiz(client, headers, course(client, headers)['id'])
    left, right = [question(client, headers, parent['id'], prompt=prompt) for prompt in ['Một', 'Hai']]
    attempt = start(client, headers, parent['id'])
    for bad in [
        [('unknown-id', None)],
        [(left['id'], 'unknown-id')],
        [(left['id'], right['correct_option_id'])],
        [(left['id'], left['correct_option_id']), (left['id'], None)],
    ]:
        assert submit(client, headers, attempt['id'], bad).status_code == 422
        assert client.get(f"{ATTEMPTS}/{attempt['id']}", headers=headers).status_code == 404

    all_empty = submit(client, headers, attempt['id'], [(left['id'], None)]).json()
    assert (all_empty['score'], all_empty['correct_count'], all_empty['blank_count']) == (0, 0, 2)
    assert all(item['selected_option_id'] is None for item in all_empty['questions'])
    abandoned = start(client, headers, parent['id'])
    assert client.delete(f"{ATTEMPTS}/{abandoned['id']}", headers=headers).status_code == 204
    assert submit(client, headers, abandoned['id'], []).status_code == 404
    assert [item['id'] for item in client.get(ATTEMPTS, headers=headers).json()['items']] == [attempt['id']]


def test_attempt_started_before_quiz_deletion_uses_existing_snapshot(client):
    headers = auth(client)
    parent = quiz(client, headers, course(client, headers)['id'])
    stored = question(client, headers, parent['id'])
    attempt = start(client, headers, parent['id'])
    assert client.delete(f"{QUIZZES}/{parent['id']}", headers=headers).status_code == 204
    result = submit(client, headers, attempt['id'], [(stored['id'], stored['correct_option_id'])]).json()
    assert (result['quiz_id'], result['correct_count'], result['question_count'], result['score']) == (None, 1, 1, 100)
    assert result['quiz_title'] == parent['title']


def test_practice_endpoints_check_account_and_parent_ownership(client):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    linked = course(client, owner)
    parent = quiz(client, owner, linked['id'])
    stored = question(client, owner, parent['id'])
    attempt = start(client, owner, parent['id'])
    assert client.get(QUIZZES, headers=other).json() == {'items': [], 'has_more': False}
    assert client.get(QUIZZES, params={'course_id': linked['id']}, headers=other).status_code == 404
    assert client.post(QUIZZES, json={'title': 'Private', 'course_id': linked['id']}, headers=other).status_code == 404
    other_quiz = quiz(client, other, course(client, other)['id'])
    assert client.patch(f"{QUIZZES}/{other_quiz['id']}", json={'course_id': linked['id']}, headers=other).status_code == 404

    quiz_path = f"{QUIZZES}/{parent['id']}"
    question_path = f"{quiz_path}/questions/{stored['id']}"
    assert client.get(quiz_path, headers=other).status_code == 404
    assert client.patch(quiz_path, json={'title': 'Không được sửa'}, headers=other).status_code == 404
    assert client.delete(quiz_path, headers=other).status_code == 404
    assert client.post(f'{quiz_path}/questions', json=QUESTION, headers=other).status_code == 404
    assert client.patch(question_path, json=QUESTION, headers=other).status_code == 404
    assert client.delete(question_path, headers=other).status_code == 404
    assert client.post(f'{quiz_path}/attempts', headers=other).status_code == 404
    assert client.delete(f"{QUIZZES}/{other_quiz['id']}/questions/{stored['id']}", headers=other).status_code == 404
    assert submit(client, other, attempt['id'], []).status_code == 404
    assert client.delete(f"{ATTEMPTS}/{attempt['id']}", headers=other).status_code == 404
    assert submit(client, owner, attempt['id'], []).status_code == 200
    assert client.get(ATTEMPTS, headers=other).json() == {'items': [], 'has_more': False}
    assert client.get(f"{ATTEMPTS}/{attempt['id']}", headers=other).status_code == 404


def test_history_and_quiz_lists_are_bounded(client):
    headers = auth(client)
    linked = course(client, headers)
    first_quiz = quiz(client, headers, linked['id'], 'Bộ thứ nhất')
    second_quiz = quiz(client, headers, linked['id'], 'Bộ thứ hai')
    first_page = client.get(QUIZZES, params={'limit': 1}, headers=headers).json()
    second_page = client.get(QUIZZES, params={'limit': 1, 'offset': 1}, headers=headers).json()
    assert first_page == {'items': [second_quiz], 'has_more': True}
    assert second_page == {'items': [first_quiz], 'has_more': False}
    question(client, headers, first_quiz['id'])
    first = start(client, headers, first_quiz['id'])
    second = start(client, headers, first_quiz['id'])
    for attempt in (second, first):
        assert submit(client, headers, attempt['id'], []).status_code == 200

    first_history = client.get(ATTEMPTS, params={'limit': 1}, headers=headers)
    second_history = client.get(ATTEMPTS, params={'limit': 1, 'offset': 1}, headers=headers).json()
    assert first_history.headers['Cache-Control'] == 'no-store'
    assert [item['id'] for item in first_history.json()['items']] == [first['id']]
    assert first_history.json()['has_more'] is True
    assert [item['id'] for item in second_history['items']] == [second['id']]
    assert second_history['has_more'] is False
    assert client.get(ATTEMPTS, params={'limit': 101}, headers=headers).status_code == 422


def test_quiz_requires_owned_course_and_question_limit(client, monkeypatch):
    headers = auth(client)
    assert client.post(QUIZZES, json={'title': 'Chưa chọn môn'}, headers=headers).status_code == 422
    assert client.post(QUIZZES, json={'title': 'Môn giả', 'course_id': 'unknown'}, headers=headers).status_code == 404
    assert client.get(QUIZZES).status_code == 401
    assert client.get(ATTEMPTS).status_code == 401
    parent = quiz(client, headers, course(client, headers)['id'])
    question(client, headers, parent['id'])
    monkeypatch.setattr('app.api.practice.MAX_QUESTIONS', 1)
    response = client.post(f"{QUIZZES}/{parent['id']}/questions", json=QUESTION, headers=headers)
    assert response.status_code == 409
    assert client.get(f"{QUIZZES}/{parent['id']}", headers=headers).json()['question_count'] == 1
