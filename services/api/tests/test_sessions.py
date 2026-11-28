from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from logging import INFO
from uuid import uuid4

import jwt

from app.core.config import get_settings
from app.core.database import get_db
from app.main import app
from app.models import AuthSession
from app.services.sessions import COOKIE, as_utc, digest

AUTH = '/api/v1/auth'
WEB = {'Origin': 'http://localhost:8081', 'X-Study-Client': 'web'}
NATIVE = {'X-Study-Client': 'native'}
ACCOUNT = {'email': 'session@example.com', 'password': 'session-test-password', 'full_name': 'Session Test'}


def login(client, headers):
    assert client.post(f'{AUTH}/register', json=ACCOUNT).status_code == 201
    response = client.post(f'{AUTH}/login', headers=headers, json=ACCOUNT)
    assert response.status_code == 200
    return response


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def session_db():
    return contextmanager(app.dependency_overrides[get_db])()


def test_cookie_expiry_preserves_instant_for_postgres_and_sqlite():
    utc = datetime(2026, 11, 25, 12, tzinfo=UTC)
    local = utc.astimezone(timezone(timedelta(hours=7)))
    assert as_utc(local) == utc and as_utc(local).tzinfo is UTC
    assert as_utc(utc.replace(tzinfo=None)) == utc


def test_native_rotation_retry_and_logout(client):
    first = login(client, NATIVE).json()
    raw = first['refresh_token']
    original = {**NATIVE, **auth(raw)}
    attempt = {'attempt': str(uuid4()), 'session_id': first['session_id']}
    with session_db() as db:
        assert db.get(AuthSession, first['session_id']).refresh_hash == digest(raw)
    rotated = client.post(f'{AUTH}/refresh', headers=original, json=attempt)
    assert rotated.status_code == 200
    next_raw = rotated.json()['refresh_token']
    assert next_raw != raw
    retry = client.post(f'{AUTH}/refresh', headers=original, json=attempt)
    assert retry.json()['refresh_token'] == next_raw
    duplicate = client.post(f'{AUTH}/refresh', headers=original, json={'attempt': str(uuid4())})
    assert duplicate.status_code == 409
    assert 'refresh_token' not in duplicate.json()
    headers = auth(rotated.json()['access_token'])
    for path in ['courses', 'documents', 'notes']:
        assert client.get(f'/api/v1/{path}', headers=headers).status_code == 200
    assert client.post(f'{AUTH}/logout', headers={**NATIVE, **auth(next_raw)}, json=attempt).status_code == 204
    assert client.get('/api/v1/users/me', headers=headers).status_code == 401
    assert client.post(f'{AUTH}/refresh', headers={**NATIVE, **auth(next_raw)}, json=attempt).status_code == 401


def test_access_expiration_and_refresh_expiration(client):
    issued = login(client, NATIVE).json()
    secret = get_settings().jwt_secret
    claims = jwt.decode(issued['access_token'], secret, algorithms=['HS256'])
    assert 0 < claims['exp'] - datetime.now(UTC).timestamp() <= 900
    claims['exp'] = datetime.now(UTC) - timedelta(seconds=1)
    expired = jwt.encode(claims, secret, algorithm='HS256')
    assert client.get('/api/v1/courses', headers=auth(expired)).status_code == 401
    headers = {**NATIVE, **auth(issued['refresh_token'])}
    refreshed = client.post(f'{AUTH}/refresh', headers=headers, json={'attempt': str(uuid4())}).json()
    assert client.get('/api/v1/courses', headers=auth(refreshed['access_token'])).status_code == 200
    with session_db() as db:
        db.get(AuthSession, issued['session_id']).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert client.post(f'{AUTH}/refresh', headers={**NATIVE, **auth(refreshed['refresh_token'])},
                       json={'attempt': str(uuid4())}).status_code == 401


def test_late_reuse_revokes_only_that_session(client):
    issued = login(client, NATIVE).json()
    other = client.post(f'{AUTH}/login', headers=NATIVE, json=ACCOUNT).json()
    headers = {**NATIVE, **auth(issued['refresh_token'])}
    assert client.post(f'{AUTH}/refresh', headers=headers, json={'attempt': str(uuid4())}).status_code == 200
    with session_db() as db:
        db.get(AuthSession, issued['session_id']).rotated_at = datetime.now(UTC) - timedelta(minutes=2)
        db.commit()
    assert client.post(f'{AUTH}/refresh', headers=headers, json={'attempt': str(uuid4())}).status_code == 401
    assert client.get('/api/v1/users/me', headers=auth(issued['access_token'])).status_code == 401
    assert client.get('/api/v1/users/me', headers=auth(other['access_token'])).status_code == 200


def test_cookie_transport_origin_and_stale_tab(client):
    client.base_url = 'https://testserver'
    response = login(client, WEB)
    assert 'refresh_token' not in response.json()
    cookie = response.headers['set-cookie'].lower()
    assert all(part in cookie for part in ['httponly', 'secure', 'samesite=lax', 'path=/api/v1/auth'])
    assert response.headers['cache-control'] == 'no-store'
    attempt = {'attempt': str(uuid4())}
    for headers in [{}, {**WEB, 'Origin': 'https://elsewhere.test'}, {**NATIVE, 'Origin': WEB['Origin']}]:
        for action in ['refresh', 'logout', 'login']:
            data = ACCOUNT if action == 'login' else attempt
            assert client.post(f'{AUTH}/{action}', headers=headers, json=data).status_code == 403
    assert client.post(f'{AUTH}/refresh', json=attempt, headers=NATIVE).status_code == 401
    assert client.get('/api/v1/courses').status_code == 401
    issued = client.post(f'{AUTH}/refresh', json=attempt, headers=WEB).json()
    assert 'access_token' in issued and 'refresh_token' not in issued
    assert client.post(f'{AUTH}/logout', json={'session_id': str(uuid4())}, headers=WEB).status_code == 204
    assert client.post(f'{AUTH}/refresh', json=attempt, headers=WEB).status_code == 200
    assert client.post(f'{AUTH}/logout', json={'session_id': issued['session_id']}, headers=WEB).status_code == 204
    assert COOKIE not in client.cookies
    assert client.post(f'{AUTH}/refresh', json=attempt, headers=WEB).status_code == 401


def test_session_credentials_stay_out_of_request_urls_and_logs(client, caplog):
    caplog.set_level(INFO)
    issued = login(client, NATIVE).json()
    refreshed = client.post(f'{AUTH}/refresh', headers={**NATIVE, **auth(issued['refresh_token'])},
                            json={'attempt': str(uuid4())})
    assert refreshed.status_code == 200
    payload = refreshed.json()
    request = client.get('/api/v1/users/me', headers=auth(payload['access_token']))
    assert request.status_code == 200
    observed = caplog.text + str(request.request.url) + str(refreshed.request.url)
    assert all(record[key] not in observed for record in (issued, payload) for key in ('access_token', 'refresh_token'))


def test_logout_with_lost_device_storage_revokes_session(client):
    issued = login(client, NATIVE).json()
    headers = {**NATIVE, **auth(issued['access_token'])}
    assert client.post(f'{AUTH}/logout', headers=headers, json={'session_id': issued['session_id']}).status_code == 204
    assert client.get('/api/v1/users/me', headers=headers).status_code == 401
    assert client.post(f'{AUTH}/refresh', headers={**NATIVE, **auth(issued['refresh_token'])},
                       json={'attempt': str(uuid4())}).status_code == 401
