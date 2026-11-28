import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import access_claims, make_access_token
from app.models import AuthSession, User
from app.schemas.contracts import SessionResponse, UserRead

COOKIE = 'study_refresh'
COOKIE_PATH = '/api/v1/auth'
LIFETIME = timedelta(days=30)


def channel(request: Request, allow_legacy: bool = False) -> str:
    client = request.headers.get('x-study-client')
    origin = request.headers.get('origin')
    if client == 'web' and origin and origin != 'null' and origin in get_settings().cors_allowed:
        return 'web'
    if not origin and 'sec-fetch-site' not in request.headers:
        if client == 'native':
            return 'native'
        if allow_legacy and client is None and COOKIE not in request.cookies:
            return 'legacy'
    raise HTTPException(403, 'Nguồn yêu cầu phiên không hợp lệ')


def credential(request: Request, client: str) -> str:
    if client == 'web':
        return request.cookies.get(COOKIE, '')
    scheme, _, value = request.headers.get('authorization', '').partition(' ')
    return value if scheme.lower() == 'bearer' else ''


def digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def as_utc(stored: datetime) -> datetime:
    # SQLite returns naive UTC; PostgreSQL can return the connection's timezone.
    return stored.replace(tzinfo=UTC) if stored.tzinfo is None else stored.astimezone(UTC)


def session_id(raw: str) -> str:
    sid, _, secret = raw.partition('.')
    return sid if len(sid) == 36 and 40 <= len(secret) <= 64 else ''


def invalid():
    return HTTPException(401, 'Phiên đã hết hạn hoặc bị thu hồi. Vui lòng đăng nhập lại.')


def revoke(db: Session, raw: str, client: str, expected: str | None):
    sid = session_id(raw)
    if sid and (expected is None or expected == sid):
        hashed = digest(raw)
        db.execute(delete(AuthSession).where(
            AuthSession.id == sid, AuthSession.client == client,
            (AuthSession.refresh_hash == hashed) | (AuthSession.previous_hash == hashed)))


def revoke_with_access(db: Session, request: Request, client: str, expected: str | None):
    # A running client may still hold its access token after device storage
    # was cleared. A different tab's cookie must never be revoked in its place.
    scheme, _, encoded = request.headers.get('authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or encoded.count('.') != 2:
        return
    claims = access_claims(encoded)
    if claims and claims['sid'] == expected:
        db.execute(delete(AuthSession).where(AuthSession.id == expected, AuthSession.client == client,
                                             AuthSession.user_id == claims['sub']))


def start_session(db: Session, user: User, request: Request, response: Response, client: str):
    now = datetime.now(UTC)
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.expires_at <= now))
    revoke(db, credential(request, client), client, None)
    sid = str(uuid4())
    raw = f'{sid}.{secrets.token_urlsafe(32)}'
    session = AuthSession(id=sid, user_id=user.id, client=client, refresh_hash=digest(raw), expires_at=now + LIFETIME)
    db.add(session)
    db.commit()
    return session_response(response, session, user, raw)


def rotate(db: Session, raw: str, client: str, attempt: UUID, expected: str | None):
    sid = session_id(raw)
    if not sid or (expected is not None and expected != sid):
        raise invalid()
    # The same high-entropy attempt ID can recover a lost response. A different
    # request with a consumed token cannot obtain its successor.
    proof = hmac.digest(get_settings().jwt_secret.encode(), f'refresh:{raw}:{attempt}'.encode(), 'sha256').hex()
    successor = f'{sid}.{proof}'
    old, new = digest(raw), digest(successor)
    now = datetime.now(UTC)
    live = (AuthSession.id == sid, AuthSession.client == client, AuthSession.expires_at > now)
    result = db.execute(update(AuthSession).where(*live, AuthSession.refresh_hash == old)
                        .values(previous_hash=old, refresh_hash=new, rotated_at=now))
    session = db.scalar(select(AuthSession).where(*live))
    if session is None:
        raise invalid()
    if result.rowcount != 1:
        if session.previous_hash != old:
            raise invalid()
        same_attempt = hmac.compare_digest(session.refresh_hash, new)
        # Briefly recover a lost response with its original attempt ID. A
        # concurrent, different attempt receives no credentials.
        grace = timedelta(minutes=2) if same_attempt else timedelta(seconds=30)
        if now - as_utc(session.rotated_at) > grace:
            db.execute(delete(AuthSession).where(*live, AuthSession.refresh_hash == session.refresh_hash)
                       .execution_options(synchronize_session=False))
            db.commit()
            raise invalid()
        if not same_attempt:
            raise HTTPException(409, 'Yêu cầu làm mới phiên đã được xử lý. Vui lòng thử lại.')
    user = db.get(User, session.user_id)
    db.commit()
    return session, user, successor


def session_response(response: Response, session: AuthSession, user: User, raw: str):
    response.headers['Cache-Control'] = 'no-store'
    if session.client == 'web':
        response.set_cookie(COOKIE, raw, path=COOKIE_PATH, httponly=True, secure=True,
                            samesite=get_settings().session_cookie_samesite, expires=as_utc(session.expires_at))
    return SessionResponse(access_token=make_access_token(user.id, session.id), session_id=session.id,
                           user=UserRead.model_validate(user), refresh_token=raw if session.client == 'native' else None)
