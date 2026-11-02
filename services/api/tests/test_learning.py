from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.flashcards import create_card, create_deck, set_card_state
from app.api.learning import learning_progress
from app.api.quizzes import create_question, create_quiz, submit_attempt
from app.core.database import Base
from app.models import QuizAttempt, User
from app.schemas.contracts import (
    FlashcardCreate, FlashcardDeckCreate, FlashcardStateUpdate, QuizAttemptSubmit,
    QuizAnswerSubmit, QuizChoiceInput, QuizCreate, QuizQuestionCreate,
)


def test_core_learning_logic_with_isolated_sqlite():
    engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(email='direct@example.com', full_name='Direct User', password_hash='not-used')
        db.add(user)
        db.commit()
        db.refresh(user)
        quiz = create_quiz(QuizCreate(title='Direct quiz'), user, db)
        question = create_question(quiz['id'], QuizQuestionCreate(
            prompt='Capital of Vietnam?', explanation='Hanoi is the capital.',
            choices=[QuizChoiceInput(content='Hanoi', is_correct=True), QuizChoiceInput(content='Hue')],
        ), user, db)
        correct_choice = next(choice for choice in question['choices'] if choice['is_correct'])
        attempt = submit_attempt(quiz['id'], QuizAttemptSubmit(answers=[
            QuizAnswerSubmit(question_id=question['id'], choice_id=correct_choice['id'])
        ]), user, db)
        assert attempt['score_percent'] == 100
        deck = create_deck(FlashcardDeckCreate(title='Direct deck'), user, db)
        card = create_card(deck['id'], FlashcardCreate(front='front', back='back'), user, db)
        learned = set_card_state(deck['id'], card['id'], FlashcardStateUpdate(remembered=True), user, db)
        assert learned['remembered'] is True
        progress = learning_progress(user, db)
        assert progress['quiz']['attempt_count'] == 1
        assert progress['flashcards']['remembered_count'] == 1
        assert db.scalar(select(func.count()).select_from(QuizAttempt)) == 1
    engine.dispose()


def auth(client, email):
    registered = client.post('/api/v1/auth/register', json={'email': email, 'full_name': 'Learning User', 'password': 'password123'})
    assert registered.status_code == 201
    token = client.post('/api/v1/auth/login', json={'email': email, 'password': 'password123'}).json()['access_token']
    return {'Authorization': f'Bearer {token}'}


def test_quiz_grading_history_progress_and_ownership(client):
    owner = auth(client, 'quiz-owner@example.com')
    other = auth(client, 'quiz-other@example.com')
    course = client.post('/api/v1/courses', headers=owner, json={'title': 'Math', 'subject': 'STEM'}).json()
    quiz_response = client.post('/api/v1/quizzes', headers=owner, json={'title': 'Algebra', 'course_id': course['id']})
    assert quiz_response.status_code == 201
    quiz = quiz_response.json()
    question_response = client.post(f"/api/v1/quizzes/{quiz['id']}/questions", headers=owner, json={
        'prompt': '2 + 2 = ?', 'explanation': 'Basic addition',
        'choices': [{'content': '3', 'is_correct': False}, {'content': '4', 'is_correct': True}],
    })
    assert question_response.status_code == 201
    question = question_response.json()
    correct_choice = next(choice for choice in question['choices'] if choice['is_correct'])
    attempt_response = client.post(f"/api/v1/quizzes/{quiz['id']}/attempts", headers=owner, json={
        'answers': [{'question_id': question['id'], 'choice_id': correct_choice['id']}],
    })
    assert attempt_response.status_code == 201
    attempt = attempt_response.json()
    assert attempt['correct_count'] == 1
    assert attempt['score_percent'] == 100
    assert attempt['answers'][0]['correct_answer'] == '4'
    assert len(client.get('/api/v1/quiz-attempts', headers=owner).json()) == 1
    assert client.get(f"/api/v1/quizzes/{quiz['id']}", headers=other).status_code == 404
    progress = client.get('/api/v1/learning/progress', headers=owner).json()
    assert progress['quiz']['attempt_count'] == 1
    assert progress['quiz']['correct_rate'] == 100
    assert progress['courses'][0]['quiz_attempt_count'] == 1
    assert client.delete(f"/api/v1/quizzes/{quiz['id']}", headers=owner).status_code == 204
    assert client.get('/api/v1/quiz-attempts', headers=owner).json() == []


def test_flashcard_crud_state_persistence_progress_and_ownership(client):
    owner = auth(client, 'cards-owner@example.com')
    other = auth(client, 'cards-other@example.com')
    deck_response = client.post('/api/v1/flashcard-decks', headers=owner, json={'title': 'Vocabulary'})
    assert deck_response.status_code == 201
    deck = deck_response.json()
    card_response = client.post(f"/api/v1/flashcard-decks/{deck['id']}/cards", headers=owner, json={'front': 'hello', 'back': 'xin chào'})
    assert card_response.status_code == 201
    card = card_response.json()
    state = client.put(f"/api/v1/flashcard-decks/{deck['id']}/cards/{card['id']}/state", headers=owner, json={'remembered': True})
    assert state.status_code == 200
    assert state.json()['remembered'] is True
    restored = client.get(f"/api/v1/flashcard-decks/{deck['id']}", headers=owner).json()
    assert restored['remembered_count'] == 1
    assert restored['cards'][0]['remembered'] is True
    assert client.get(f"/api/v1/flashcard-decks/{deck['id']}", headers=other).status_code == 404
    progress = client.get('/api/v1/learning/progress', headers=owner).json()
    assert progress['flashcards'] == {'studied_count': 1, 'remembered_count': 1, 'not_remembered_count': 0}
    assert client.delete(f"/api/v1/flashcard-decks/{deck['id']}", headers=owner).status_code == 204
    assert client.get('/api/v1/learning/progress', headers=owner).json()['flashcards']['studied_count'] == 0


def test_learning_validation_and_authentication(client):
    headers = auth(client, 'validation@example.com')
    assert client.post('/api/v1/quizzes', headers=headers, json={'title': '   '}).status_code == 422
    quiz = client.post('/api/v1/quizzes', headers=headers, json={'title': 'Valid'}).json()
    invalid = client.post(f"/api/v1/quizzes/{quiz['id']}/questions", headers=headers, json={
        'prompt': 'Question', 'choices': [{'content': 'A', 'is_correct': True}, {'content': 'B', 'is_correct': True}],
    })
    assert invalid.status_code == 422
    assert client.get('/api/v1/quizzes').status_code == 401
    assert client.get('/api/v1/flashcard-decks').status_code == 401
    assert client.get('/api/v1/learning/progress').status_code == 401


def test_flashcard_state_put_is_allowed_by_cors(client):
    response = client.options('/api/v1/flashcard-decks/deck/cards/card/state', headers={
        'Origin': 'http://localhost:8081',
        'Access-Control-Request-Method': 'PUT',
        'Access-Control-Request-Headers': 'authorization,content-type',
    })
    assert response.status_code == 200
    assert 'PUT' in response.headers['access-control-allow-methods']


def test_whitespace_only_user_name_is_rejected(client):
    response = client.post('/api/v1/auth/register', json={'email': 'blank-name@example.com', 'full_name': '  ', 'password': 'password123'})
    assert response.status_code == 422
