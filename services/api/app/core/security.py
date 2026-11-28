from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models import AuthSession, User

hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return hasher.hash(password)


def check_password(password: str, hashed: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def make_access_token(user_id: str, session_id: str) -> str:
    expires = datetime.now(UTC) + timedelta(seconds=get_settings().access_token_ttl_seconds)
    claims = {'sub': user_id, 'sid': session_id, 'exp': expires, 'jti': str(uuid4())}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm='HS256')


def access_claims(encoded: str) -> dict | None:
    try:
        return jwt.decode(encoded, get_settings().jwt_secret, algorithms=['HS256'],
                          options={'require': ['sub', 'sid', 'exp']})
    except jwt.InvalidTokenError:
        return None


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    unauthorized = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Phiên đăng nhập không hợp lệ')
    if not credentials or credentials.scheme.lower() != 'bearer':
        raise unauthorized
    claims = access_claims(credentials.credentials)
    if not claims:
        raise unauthorized
    user = db.scalar(select(User).join(AuthSession).where(
        AuthSession.id == claims['sid'], User.id == claims['sub'],
        AuthSession.expires_at > datetime.now(UTC)))
    if not user:
        raise unauthorized
    return user
