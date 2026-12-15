import base64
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
from app.services.vision import (
    SYSTEM_PROMPT,
    GeminiAnswer,
    GeminiVisionModel,
    HourlyLimiter,
    ImageExplainer,
    VisionBlocked,
    VisionError,
    VisionMisconfigured,
    VisionRateLimited,
    VisionRejected,
    build_image_explainer,
    build_prompt,
    ImageUnreadable,
    parse_transcript,
    parse_work,
    sniff_image,
)

SECRET = 'test-secret-do-not-use-outside-tests'
IMAGE_URL = '/api/v1/tutor/image'
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32
JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 32


def gemini_reply(text='Ảnh là phương trình bậc hai.', finish='STOP'):
    return {'candidates': [{'content': {'role': 'model', 'parts': [{'text': text}]}, 'finishReason': finish}]}


class FakeGemini:
    """Server giả lập generateContent: ghi lại request, trả JSON hoặc lỗi theo cấu hình."""

    def __init__(self):
        self.requests, self.reply, self.status = [], gemini_reply(), 200
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.requests.append({'path': self.path, 'key': self.headers.get('x-goog-api-key'), 'body': body})
                payload = json.dumps(owner.reply, ensure_ascii=False).encode()
                self.send_response(owner.status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}/v1beta'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def gemini():
    server = FakeGemini()
    yield server
    server.close()


def model(url, **kwargs):
    options = {'api_key': 'test-gemini-key', 'model': 'gemini-test', 'timeout': 5, 'max_output_tokens': 512, **kwargs}
    return GeminiVisionModel(url, **options)


def test_settings_keep_vision_off_and_key_only_for_google():
    settings = Settings(_env_file=None, jwt_secret=SECRET)
    assert settings.vision_active is False and build_image_explainer(settings) is None
    # Chỉ cần khóa: VISION_ENABLED để trống thì tự bật; đặt false thì tắt hẳn.
    assert Settings(_env_file=None, jwt_secret=SECRET, gemini_api_key='k', vision_enabled='').vision_active is True
    assert Settings(_env_file=None, jwt_secret=SECRET, gemini_api_key='k', vision_enabled='false').vision_active is False
    assert Settings(_env_file=None, jwt_secret=SECRET, tutor_enabled='').tutor_enabled is False
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret=SECRET, vision_enabled=True)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret=SECRET, vision_enabled=True, gemini_api_key='   ')
    for base in ('http://generativelanguage.googleapis.com/v1beta', 'https://example.com/v1beta',
                 'https://user:pw@generativelanguage.googleapis.com/v1beta'):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, jwt_secret=SECRET, gemini_api_base=base)
    for name in ('../models/x', 'Gemini Flash', 'gemini?key=1', ''):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, jwt_secret=SECRET, gemini_model=name)
    enabled = Settings(_env_file=None, jwt_secret=SECRET, vision_enabled=True, gemini_api_key='k', gemini_model='gemini-3.5-flash-lite')
    explainer = build_image_explainer(enabled)
    assert explainer is not None and explainer.model_name == 'gemini-3.5-flash-lite'
    assert explainer.model.endpoint == 'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent'


def test_sniff_image_uses_magic_bytes():
    assert sniff_image(JPEG) == 'image/jpeg'
    assert sniff_image(PNG) == 'image/png'
    assert sniff_image(b'RIFF\x00\x00\x00\x00WEBPVP8 ') == 'image/webp'
    assert sniff_image(b'\x00\x00\x00\x18ftypheic\x00\x00') == 'image/heic'
    assert sniff_image(b'%PDF-1.7') is None and sniff_image(b'<svg></svg>') is None


def test_request_sends_image_inline_and_key_in_header(gemini):
    answer = model(gemini.url)('system', 'Giải thích ảnh', PNG, 'image/png')
    assert answer == GeminiAnswer(text='Ảnh là phương trình bậc hai.')
    sent = gemini.requests[0]
    assert sent['path'] == '/v1beta/models/gemini-test:generateContent'
    assert sent['key'] == 'test-gemini-key' and 'test-gemini-key' not in sent['path']
    body = sent['body']
    assert body['system_instruction'] == {'parts': [{'text': 'system'}]}
    image, text = body['contents'][0]['parts']
    assert image['inline_data']['mime_type'] == 'image/png'
    assert base64.b64decode(image['inline_data']['data']) == PNG
    assert text == {'text': 'Giải thích ảnh'}
    assert body['generationConfig'] == {'maxOutputTokens': 512}
    model(gemini.url)('system', 'Tạo JSON', PNG, 'image/png', json_output=True)
    assert gemini.requests[1]['body']['generationConfig'] == {'maxOutputTokens': 512, 'responseMimeType': 'application/json'}


def test_prompts_carry_course_and_stay_within_reading():
    prompt = build_prompt('explain', 'trục tung', ('Giải tích 1', 'Toán'))
    assert prompt.startswith('Ảnh thuộc môn học "Giải tích 1 (Toán)"')
    assert '"""trục tung"""' in prompt and 'Không chấm bài làm và không tạo câu hỏi' in prompt
    assert build_prompt('explain', None).startswith('Giải thích nội dung hình ảnh')
    work = build_prompt('transcribe_work', None)
    assert 'Chỉ CHÉP LẠI' in work and 'không chấm' in work


def test_parse_work_splits_problem_and_attempt():
    assert parse_work('{"problem": " 2x + 3 = 7 ", "attempt": "2x = 10\\nx = 5"}') == ('2x + 3 = 7', '2x = 10\nx = 5')
    assert parse_work('```json\n{"problem": "", "attempt": "x = 2"}\n```') == ('', 'x = 2')
    # Ảnh chỉ có đề: attempt rỗng, không bao giờ đổ JSON thô vào ô bài làm.
    assert parse_work('{"readable": true, "problem": "Giải x^2 - 5x + 6 = 0", "attempt": ""}') == ('Giải x^2 - 5x + 6 = 0', '')
    for raw in ('x = 2\ny = 3', '{"readable": false, "issue": "ảnh quá mờ", "problem": "", "attempt": ""}',
                '{"problem": "", "attempt": ""}'):
        with pytest.raises(ImageUnreadable):
            parse_work(raw)
    with pytest.raises(ImageUnreadable) as caught:
        parse_work('{"readable": false, "issue": "ảnh quá mờ."}')
    assert 'ảnh quá mờ' in caught.value.detail


def test_transcript_rejects_unreadable_images_instead_of_saving_a_refusal():
    assert parse_transcript('{"readable": true, "issue": "", "text": "Bài 8. Quang hợp"}') == 'Bài 8. Quang hợp'
    assert parse_transcript('Bài 8. Quang hợp') == 'Bài 8. Quang hợp'
    for raw in ('{"readable": false, "issue": "ảnh chỉ là nhiễu màu", "text": ""}', '{"readable": true, "text": "  "}', '{"text": '):
        with pytest.raises(ImageUnreadable):
            parse_transcript(raw)


def test_response_parsing_handles_blocks_truncation_and_thoughts(gemini):
    call = model(gemini.url)
    gemini.reply = {'promptFeedback': {'blockReason': 'SAFETY'}}
    with pytest.raises(VisionBlocked):
        call('s', 'p', PNG, 'image/png')
    gemini.reply = {'candidates': [{'finishReason': 'SAFETY'}]}
    with pytest.raises(VisionBlocked):
        call('s', 'p', PNG, 'image/png')
    gemini.reply = gemini_reply('Một phần', finish='MAX_TOKENS')
    assert call('s', 'p', PNG, 'image/png') == GeminiAnswer(text='Một phần', truncated=True)
    gemini.reply = {'candidates': [{'content': {'parts': [{'text': 'nháp', 'thought': True}, {'text': 'Kết quả'}]},
                                    'finishReason': 'STOP'}]}
    assert call('s', 'p', PNG, 'image/png').text == 'Kết quả'
    gemini.reply = {'candidates': [{'content': {'parts': []}, 'finishReason': 'STOP'}]}
    with pytest.raises(VisionError):
        call('s', 'p', PNG, 'image/png')


@pytest.mark.parametrize(('status', 'error', 'expected'), [
    (429, {'code': 429, 'status': 'RESOURCE_EXHAUSTED', 'message': 'Quota exceeded'}, VisionRateLimited),
    (400, {'code': 400, 'status': 'INVALID_ARGUMENT', 'message': 'API key not valid. Please pass a valid API key.'}, VisionMisconfigured),
    (403, {'code': 403, 'status': 'PERMISSION_DENIED', 'message': 'denied'}, VisionMisconfigured),
    (404, {'code': 404, 'status': 'NOT_FOUND', 'message': 'models/x is not found'}, VisionMisconfigured),
    (400, {'code': 400, 'status': 'INVALID_ARGUMENT', 'message': 'Unable to process input image.'}, VisionRejected),
    (500, {'code': 500, 'status': 'INTERNAL', 'message': 'oops'}, VisionError),
])
def test_http_errors_map_to_friendly_errors(gemini, status, error, expected):
    gemini.status, gemini.reply = status, {'error': error}
    with pytest.raises(expected) as raised:
        model(gemini.url)('s', 'p', PNG, 'image/png')
    assert type(raised.value) is expected


def test_unreachable_gemini_is_a_vision_error():
    with pytest.raises(VisionError):
        model('http://127.0.0.1:9/v1beta', timeout=1)('s', 'p', PNG, 'image/png')


def test_hourly_limiter_counts_per_user_and_window():
    now = [0.0]
    limiter = HourlyLimiter(2, window=60, clock=lambda: now[0])
    assert limiter.allow('a') and limiter.allow('a') and not limiter.allow('a')
    assert limiter.allow('b')
    now[0] = 61
    assert limiter.allow('a')


class StubModel:
    def __init__(self):
        self.calls, self.error, self.reply = [], None, 'Đây là đồ thị hàm số y = x^2.'

    def __call__(self, system, prompt, image, mime_type, json_output=False):
        self.calls.append({'system': system, 'prompt': prompt, 'image': image, 'mime_type': mime_type, 'json': json_output})
        if self.error:
            raise self.error
        return GeminiAnswer(text=self.reply)


@pytest.fixture
def stub():
    return StubModel()


@pytest.fixture
def vision_client(stub):
    database = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(database)
    explainer = ImageExplainer(stub, model_name='gemini-test', max_image_mb=1, limiter=HourlyLimiter(3))
    api = create_app(image_explainer=explainer)

    def override_db():
        with Session(database) as session:
            yield session

    api.dependency_overrides[get_db] = override_db
    with TestClient(api) as client:
        yield client
    database.dispose()


def upload(client, headers, content=PNG, **fields):
    return client.post(IMAGE_URL, headers=headers, files={'file': ('anh.png', content, 'image/png')}, data=fields)


def test_route_only_exists_when_enabled(client, vision_client):
    assert client.get('/api/v1/health').json()['vision_enabled'] is False
    assert client.post(IMAGE_URL, files={'file': ('a.png', PNG, 'image/png')}).status_code == 404
    assert vision_client.get('/api/v1/health').json() == {'status': 'ok', 'version': '0.1.0', 'ai_enabled': False,
                                                          'vision_enabled': True}


def test_image_explain_needs_login_and_returns_answer(vision_client, stub):
    assert vision_client.post(IMAGE_URL, files={'file': ('a.png', PNG, 'image/png')}).status_code == 401
    headers = auth(vision_client)
    response = upload(vision_client, headers, question='  Đồ thị này là gì?  ')
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    assert response.json() == {'mode': 'explain', 'answer': 'Đây là đồ thị hàm số y = x^2.', 'model': 'gemini-test',
                               'truncated': False, 'problem': None, 'attempt': None}
    call = stub.calls[0]
    assert call['image'] == PNG and call['mime_type'] == 'image/png' and call['system'] == SYSTEM_PROMPT
    assert '"""Đồ thị này là gì?"""' in call['prompt']
    stub.reply = '{"readable": true, "issue": "", "text": "y = x^2"}'
    transcribe = upload(vision_client, headers, content=JPEG, mode='transcribe')
    assert transcribe.json()['mode'] == 'transcribe' and stub.calls[1]['mime_type'] == 'image/jpeg'
    assert transcribe.json()['answer'] == 'y = x^2' and stub.calls[1]['json'] is True
    stub.reply = '{"readable": false, "issue": "ảnh trống", "text": ""}'
    unreadable = upload(vision_client, headers, mode='transcribe')
    assert unreadable.status_code == 422 and 'ảnh trống' in unreadable.json()['detail']
    assert 'Chép lại' in stub.calls[1]['prompt'] and 'Câu hỏi' not in stub.calls[1]['prompt']


def test_image_validation_happens_before_calling_gemini(vision_client, stub):
    headers = auth(vision_client)
    # Tên và Content-Type giả là ảnh nhưng nội dung là PDF: vẫn bị chặn.
    assert upload(vision_client, headers, content=b'%PDF-1.7 fake').status_code == 415
    assert upload(vision_client, headers, content=b'').status_code == 422
    assert upload(vision_client, headers, content=PNG + b'\x00' * (1024 * 1024)).status_code == 413
    assert upload(vision_client, headers, question='x' * 2001).status_code == 422
    assert upload(vision_client, headers, mode='draw').status_code == 422
    assert stub.calls == []


def test_gemini_errors_and_user_limit_become_http_errors(vision_client, stub):
    headers = auth(vision_client)
    stub.error = VisionRateLimited()
    limited = upload(vision_client, headers)
    assert limited.status_code == 429 and 'Gemini' in limited.json()['detail']
    stub.error = VisionError()
    assert upload(vision_client, headers).status_code == 503
    stub.error = None
    assert upload(vision_client, headers).status_code == 200
    # Giới hạn 3 ảnh/giờ trong fixture: lượt thứ tư bị chặn mà không gọi Gemini.
    calls = len(stub.calls)
    blocked = upload(vision_client, headers)
    assert blocked.status_code == 429 and len(stub.calls) == calls
    other = auth(vision_client, 'other@example.com')
    assert upload(vision_client, other).status_code == 200


def test_course_context_is_owner_scoped(vision_client, stub):
    owner = auth(vision_client, 'owner@example.com')
    other = auth(vision_client, 'other@example.com')
    course = vision_client.post('/api/v1/courses', headers=owner, json={'title': 'Giải tích 1', 'subject': 'Toán'}).json()
    response = upload(vision_client, owner, course_id=course['id'])
    assert response.status_code == 200, response.text
    assert 'Giải tích 1 (Toán)' in stub.calls[0]['prompt']
    assert upload(vision_client, other, course_id=course['id']).status_code == 404
    assert len(stub.calls) == 1


def test_gemini_never_grades_or_writes_quizzes(vision_client, stub):
    headers = auth(vision_client)
    # Sửa bài và trắc nghiệm là việc của model tự huấn luyện: không có chế độ hay endpoint Gemini cho chúng.
    assert upload(vision_client, headers, mode='correct').status_code == 422
    assert vision_client.post(IMAGE_URL + '/quiz', headers=headers, files={'file': ('a.png', PNG, 'image/png')}).status_code in (404, 405)
    assert stub.calls == []


def test_transcribe_work_returns_text_for_the_local_tutor(vision_client, stub):
    headers = auth(vision_client)
    stub.reply = json.dumps({'problem': 'Giải 2x + 3 = 7', 'attempt': '2x = 10\nx = 5'}, ensure_ascii=False)
    body = upload(vision_client, headers, mode='transcribe_work').json()
    assert stub.calls[0]['json'] is True
    assert body['problem'] == 'Giải 2x + 3 = 7' and body['attempt'] == '2x = 10\nx = 5'
    assert body['answer'] == 'Đề bài:\nGiải 2x + 3 = 7\n\nBài làm:\n2x = 10\nx = 5'
    stub.reply = 'Đây là đồ thị.'
    plain = upload(vision_client, headers).json()
    assert plain['problem'] is None and plain['attempt'] is None and stub.calls[1]['json'] is False
