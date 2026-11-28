import pytest
from test_foundation import auth
from test_practice import ATTEMPTS, QUIZZES, course, question, quiz, start, submit

PROGRESS = '/api/v1/progress'


def review(client, headers, attempt_id):
    return client.post(f'{ATTEMPTS}/{attempt_id}/review', headers=headers)


def test_review_uses_only_wrong_and_blank_snapshot_questions_after_deletion(client):
    headers = auth(client)
    linked = course(client, headers)
    parent = quiz(client, headers, linked['id'])
    correct, wrong, blank = [question(client, headers, parent['id'], prompt=f'Câu {number}') for number in range(1, 4)]
    original = start(client, headers, parent['id'])
    assert original['source_attempt_id'] is None
    result_path = f"{ATTEMPTS}/{original['id']}"
    source = submit(client, headers, original['id'], [
        (correct['id'], correct['correct_option_id']), (wrong['id'], wrong['options'][1]['id']),
    ]).json()
    assert (source['correct_count'], source['blank_count']) == (1, 1)
    assert client.delete(f"{QUIZZES}/{parent['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/courses/{linked['id']}", headers=headers).status_code == 204

    response = review(client, headers, original['id'])
    assert response.status_code == 201
    started = response.json()
    assert started['id'] != original['id']
    assert started['source_attempt_id'] == original['id']
    assert (started['quiz_id'], started['quiz_title']) == (None, parent['title'])
    assert (started['course_id'], started['course_title']) == (linked['id'], linked['title'])
    assert started['questions'] == [
        {'id': item['id'], 'prompt': item['prompt'], 'options': item['options']} for item in (wrong, blank)
    ]
    assert submit(client, headers, started['id'], [(correct['id'], correct['correct_option_id'])]).status_code == 422

    selection = [(item['id'], item['correct_option_id']) for item in (wrong, blank)]
    result = submit(client, headers, started['id'], selection).json()
    assert (result['correct_count'], result['blank_count'], result['question_count'], result['score']) == (2, 0, 2, 100)
    assert result['source_attempt_id'] == original['id']
    assert submit(client, headers, started['id'], []).json() == result
    assert client.get(result_path, headers=headers).json() == {**source, 'quiz_id': None}
    assert review(client, headers, started['id']).status_code == 409
    summaries = client.get(ATTEMPTS, headers=headers).json()['items']
    assert [(item['id'], item['source_attempt_id']) for item in summaries] == [(started['id'], original['id']), (original['id'], None)]


@pytest.mark.parametrize('answer_wrong', [False, True])
def test_all_wrong_or_all_blank_can_review_every_question(client, answer_wrong):
    headers = auth(client)
    parent = quiz(client, headers, course(client, headers)['id'])
    items = [question(client, headers, parent['id'], prompt=f'Câu {index}') for index in range(2)]
    original = start(client, headers, parent['id'])
    selections = [(item['id'], item['options'][1]['id']) for item in items] if answer_wrong else []
    assert submit(client, headers, original['id'], selections).status_code == 200
    response = review(client, headers, original['id'])
    assert response.status_code == 201
    assert response.json()['questions'] == original['questions']


def test_review_rejects_pending_and_foreign_attempts(client):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    parent = quiz(client, owner, course(client, owner)['id'])
    question(client, owner, parent['id'])
    pending = start(client, owner, parent['id'])
    assert review(client, owner, pending['id']).status_code == 409
    assert review(client, other, pending['id']).status_code == 404
    assert review(client, {}, pending['id']).status_code == 401
    assert submit(client, owner, pending['id'], []).status_code == 200
    assert review(client, other, pending['id']).status_code == 404
    assert client.get(ATTEMPTS, headers=other).json()['items'] == []


def test_progress_uses_weighted_submitted_totals_and_paged_course_groups(client):
    owner = auth(client, 'owner@example.com')
    other = auth(client, 'other@example.com')
    first_course = course(client, owner, 'Tên cũ')
    first_quiz = quiz(client, owner, first_course['id'])
    items = [question(client, owner, first_quiz['id'], prompt=f'Câu {index}') for index in range(3)]
    selections = [(item['id'], item['correct_option_id']) for item in items]
    initial = start(client, owner, first_quiz['id'])
    assert submit(client, owner, initial['id'], selections[:1]).status_code == 200
    retry = review(client, owner, initial['id']).json()
    assert submit(client, owner, retry['id'], selections[1:2]).status_code == 200
    assert client.patch(f"/api/v1/courses/{first_course['id']}", headers=owner, json={'title': 'Tên mới'}).status_code == 200
    current_group = client.get(PROGRESS, headers=owner).json()['courses'][0]
    assert (current_group['course_title'], current_group['course_exists']) == ('Tên mới', True)

    newest_first_course = start(client, owner, first_quiz['id'])
    assert submit(client, owner, newest_first_course['id'], selections).status_code == 200
    assert client.delete(f"/api/v1/courses/{first_course['id']}", headers=owner).status_code == 204
    start(client, owner, first_quiz['id'])  # Pending rows do not count.

    second_course = course(client, owner, 'Môn thứ hai')
    second_quiz = quiz(client, owner, second_course['id'])
    question(client, owner, second_quiz['id'])
    last = start(client, owner, second_quiz['id'])
    assert submit(client, owner, last['id'], []).status_code == 200

    other_quiz = quiz(client, other, course(client, other, 'Môn của B')['id'])
    other_question = question(client, other, other_quiz['id'])
    private = start(client, other, other_quiz['id'])
    assert submit(client, other, private['id'], [(other_question['id'], other_question['correct_option_id'])]).status_code == 200

    response = client.get(PROGRESS, headers=owner, params={'recent_limit': 2, 'course_limit': 1})
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    data = response.json()
    metric_fields = ['attempt_count', 'original_count', 'review_count', 'correct_count', 'question_count', 'accuracy']
    assert [data[field] for field in metric_fields] == [4, 3, 1, 5, 9, 55.56]
    assert [item['id'] for item in data['recent_attempts']] == [last['id'], newest_first_course['id']]
    assert data['latest_attempt'] == data['recent_attempts'][0]
    assert all('questions' not in row for row in data['recent_attempts'])
    assert data['has_more_courses'] is True
    assert [item['course_id'] for item in data['courses']] == [second_course['id']]
    assert data['courses'][0]['course_exists'] is True

    second_page = client.get(PROGRESS, headers=owner, params={'course_limit': 1, 'course_offset': 1}).json()
    assert second_page['has_more_courses'] is False
    assert len(second_page['courses']) == 1
    group = second_page['courses'][0]
    assert (group['course_id'], group['course_title'], group['course_exists']) == (first_course['id'], 'Tên mới', False)
    assert [group[field] for field in metric_fields] == [3, 2, 1, 5, 8, 62.5]

    other_progress = client.get(PROGRESS, headers=other).json()
    assert [other_progress[field] for field in metric_fields] == [1, 1, 0, 1, 1, 100]
    assert other_progress['latest_attempt']['id'] == private['id']
    assert [item['course_title'] for item in other_progress['courses']] == ['Môn của B']


def test_progress_groups_attempts_without_course_and_has_an_empty_state(client):
    assert client.get(PROGRESS).status_code == 401
    headers = auth(client)
    assert client.get(PROGRESS, headers=headers).json() == {
        'attempt_count': 0, 'original_count': 0, 'review_count': 0, 'correct_count': 0, 'question_count': 0,
        'accuracy': None, 'latest_attempt': None, 'recent_attempts': [], 'courses': [], 'has_more_courses': False,
    }
    for params in ({'recent_limit': 21}, {'course_limit': 0}, {'course_offset': -1}):
        assert client.get(PROGRESS, headers=headers, params=params).status_code == 422
    linked = course(client, headers)
    parent = quiz(client, headers, linked['id'])
    question(client, headers, parent['id'])
    assert client.delete(f"/api/v1/courses/{linked['id']}", headers=headers).status_code == 204
    unassigned = start(client, headers, parent['id'])
    assert submit(client, headers, unassigned['id'], []).status_code == 200
    data = client.get(PROGRESS, headers=headers).json()
    assert data['courses'] == [{
        'course_id': None, 'course_title': None, 'course_exists': False, 'latest_submitted_at': data['latest_attempt']['submitted_at'],
        'attempt_count': 1, 'original_count': 1, 'review_count': 0, 'correct_count': 0, 'question_count': 1, 'accuracy': 0,
    }]
