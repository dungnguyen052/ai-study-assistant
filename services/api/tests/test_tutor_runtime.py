import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from test_foundation import auth

from app.core.config import Settings
from app.core.database import Base, get_db
from app.main import create_app
from app.services.practice_oracle import resolve_practice_oracle
from app.services.tutor_engine import MODEL_ID, MODEL_REVISION, TutorEngine, TutorRequest
from app.services.tutor_runtime import LlamaCppTutorModel, build_tutor_engine

SECRET = 'test-secret-do-not-use-outside-tests'
TUTOR_URL = '/api/v1/tutor/answer'
PROMPT = 'Chu vi hình chữ nhật dài 7 cm, rộng 5 cm là bao nhiêu?'
EXPLANATION = 'Chu vi = (7 + 5) × 2 = 24 cm.'


class FakeServer:
    """Server giả lập llama.cpp: ghi lại request, trả nội dung hoặc lỗi theo cấu hình."""

    def __init__(self):
        self.requests, self.reply, self.status = [], 'Câu trả lời của gia sư.', 200
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append({'path': self.path, 'auth': self.headers.get('Authorization'), 'body': body})
                reply = owner.reply(body) if callable(owner.reply) else owner.reply
                payload = reply if isinstance(reply, bytes) else json.dumps(
                    {'choices': [{'message': {'role': 'assistant', 'content': reply}}]}, ensure_ascii=False).encode()
                self.send_response(owner.status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_server():
    server = FakeServer()
    yield server
    server.close()


def model(url, **options):
    return LlamaCppTutorModel(url, api_key=options.get('api_key', 'local-key'), timeout=options.get('timeout', 5),
                              max_tokens=256, lora_id=0)


def test_model_client_sends_runtime_messages_and_switches_lora_per_variant(fake_server):
    messages = [{'role': 'system', 'content': 'Giải thích rõ từng bước.'}, {'role': 'user', 'content': '{"question": "x"}'}]
    client = model(fake_server.url)
    assert client('final', messages) == 'Câu trả lời của gia sư.'
    assert client('base', messages) == 'Câu trả lời của gia sư.'
    final, base = (request['body'] for request in fake_server.requests)
    assert fake_server.requests[0]['path'] == '/v1/chat/completions'
    assert fake_server.requests[0]['auth'] == 'Bearer local-key'
    assert final['messages'] == messages and final['temperature'] == 0 and final['max_tokens'] == 256
    assert final['lora'] == [{'id': 0, 'scale': 1.0}] and base['lora'] == [{'id': 0, 'scale': 0.0}]


@pytest.mark.parametrize('status, reply', [(500, 'lỗi'), (200, b'not json'), (200, b'{"choices": []}'), (200, '   ')])
def test_model_client_turns_bad_responses_into_runtime_errors(fake_server, status, reply):
    fake_server.status, fake_server.reply = status, reply
    with pytest.raises(RuntimeError):
        model(fake_server.url)('final', [{'role': 'user', 'content': 'x'}])


def test_model_client_reports_unreachable_server():
    with pytest.raises(RuntimeError):
        model('http://127.0.0.1:9', timeout=1)('base', [{'role': 'user', 'content': 'x'}])


def test_adapter_failure_falls_back_to_base(fake_server):
    fake_server.reply = lambda body: '' if body['lora'][0]['scale'] == 1.0 else 'Base trả lời.'
    digest = 'c' * 64
    selection = {'selected_model': 'final', 'fallback_model': 'base', 'model_id': MODEL_ID,
                 'model_revision': MODEL_REVISION, 'acceptance_status': 'AUTO_CHECKS_PASSED',
                 'accepted_adapter': {'path': 'adapter', 'training_manifest_sha256': digest}}
    engine = TutorEngine(model(fake_server.url), selection=selection, final_manifest_sha256=digest)
    reply = engine.answer(None, None, TutorRequest(mode='explain', question='Phân số là gì?'))
    assert (reply.model, reply.answer) == ('base', 'Base trả lời.')
    assert [request['body']['lora'][0]['scale'] for request in fake_server.requests] == [1.0, 0.0]


def test_settings_keep_tutor_off_and_model_server_on_loopback():
    settings = Settings(_env_file=None, jwt_secret=SECRET)
    assert settings.tutor_enabled is False and build_tutor_engine(settings) is None
    for url in ('http://10.0.0.5:8085', 'https://127.0.0.1:8085', 'http://example.com', 'http://user:pw@127.0.0.1:1'):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, jwt_secret=SECRET, tutor_llm_url=url)
    assert Settings(_env_file=None, jwt_secret=SECRET, tutor_llm_url='http://localhost:8085/').tutor_llm_url == 'http://localhost:8085'


def test_selection_file_enables_adapter_only_with_matching_manifest(tmp_path):
    manifest = tmp_path / 'training-manifest.json'
    manifest.write_text('{"global_step": 216}', encoding='utf-8')
    selection = {'selected_model': 'final', 'fallback_model': 'base', 'model_id': MODEL_ID,
                 'model_revision': MODEL_REVISION, 'acceptance_status': 'AUTO_CHECKS_PASSED',
                 'accepted_adapter': {'path': 'adapter',
                                      'training_manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()},
                 'training_manifest_path': 'training-manifest.json'}
    path = tmp_path / 'tutor-selection.json'
    path.write_text(json.dumps(selection), encoding='utf-8')
    enabled = dict(_env_file=None, jwt_secret=SECRET, tutor_enabled=True, tutor_selection_path=str(path))
    assert build_tutor_engine(Settings(**enabled)).model == 'final'
    manifest.write_text('{"global_step": 1}', encoding='utf-8')
    assert build_tutor_engine(Settings(**enabled)).model == 'base'
    assert build_tutor_engine(Settings(**{**enabled, 'tutor_selection_path': str(tmp_path / 'missing.json')})).model == 'base'
    assert build_tutor_engine(Settings(_env_file=None, jwt_secret=SECRET, tutor_enabled=True)).model == 'base'


@pytest.fixture
def practice_client(fake_server):
    database = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(database)
    api = create_app(tutor_engine=TutorEngine(model(fake_server.url)), resolve_tutor_oracle=resolve_practice_oracle)

    def override_db():
        with Session(database) as session:
            yield session

    api.dependency_overrides[get_db] = override_db
    with TestClient(api) as client:
        yield client
    database.dispose()


def add_question(client, headers, *, explanation=EXPLANATION, answer_index=1):
    course = client.post('/api/v1/courses', headers=headers, json={'title': 'Toán'}).json()
    quiz = client.post('/api/v1/practice/quizzes', headers=headers, json={'title': 'Hình học', 'course_id': course['id']})
    assert quiz.status_code == 201, quiz.text
    question = client.post(f'/api/v1/practice/quizzes/{quiz.json()["id"]}/questions', headers=headers,
                           json={'prompt': PROMPT, 'options': ['12 cm', '24 cm', '35 cm'],
                                 'correct_option_index': answer_index, 'explanation': explanation})
    assert question.status_code == 201, question.text
    return course


def practice_reply(options, index):
    return json.dumps({'prompt': PROMPT, 'options': options, 'correct_option_index': index, 'explanation': EXPLANATION},
                      ensure_ascii=False)


def test_practice_uses_the_owners_question_as_oracle(practice_client, fake_server):
    owner = auth(practice_client, 'owner@example.com')
    add_question(practice_client, owner)
    fake_server.reply = practice_reply(['20 cm', '24 cm', '35 cm', '12 cm'], 1)
    reply = practice_client.post(TUTOR_URL, headers=owner, json={'mode': 'practice', 'question': PROMPT}).json()
    assert reply['status'] == 'answered'
    assert reply['practice']['options'][reply['practice']['correct_option_index']] == '24 cm'
    sent = json.loads(fake_server.requests[-1]['body']['messages'][1]['content'])
    assert sent['verified_practice'] == {'prompt': PROMPT, 'answer': '24 cm', 'explanation': EXPLANATION}
    fake_server.reply = practice_reply(['20 cm', '24 cm', '35 cm'], 0)
    wrong = practice_client.post(TUTOR_URL, headers=owner, json={'mode': 'practice', 'question': PROMPT}).json()
    assert wrong['status'] == 'needs_verification'


def test_practice_never_uses_another_users_question_or_unexplained_ones(practice_client, fake_server):
    owner = auth(practice_client, 'owner@example.com')
    other = auth(practice_client, 'other@example.com')
    add_question(practice_client, owner)
    calls = len(fake_server.requests)
    foreign = practice_client.post(TUTOR_URL, headers=other, json={'mode': 'practice', 'question': PROMPT}).json()
    assert foreign['status'] == 'needs_verification'
    assert len(fake_server.requests) == calls
    third = auth(practice_client, 'third@example.com')
    add_question(practice_client, third, explanation=None)
    assert practice_client.post(TUTOR_URL, headers=third, json={'mode': 'practice', 'question': PROMPT}).json()[
        'status'] == 'needs_verification'


def test_ambiguous_duplicate_questions_are_not_used(practice_client, fake_server):
    owner = auth(practice_client, 'owner@example.com')
    add_question(practice_client, owner)
    add_question(practice_client, owner, answer_index=2)
    calls = len(fake_server.requests)
    reply = practice_client.post(TUTOR_URL, headers=owner, json={'mode': 'practice', 'question': PROMPT}).json()
    assert reply['status'] == 'needs_verification' and len(fake_server.requests) == calls


def test_model_server_down_returns_friendly_503(practice_client, fake_server):
    owner = auth(practice_client, 'owner@example.com')
    fake_server.status, fake_server.reply = 500, 'lỗi'
    response = practice_client.post(TUTOR_URL, headers=owner, json={'mode': 'explain', 'question': 'Phân số là gì?'})
    assert response.status_code == 503
    assert 'thử lại' in response.json()['detail']
