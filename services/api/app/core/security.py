from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.database import get_db
from app.models import User

hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return hasher.hash(password)


def check_password(password: str, hashed: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def make_access_token(user_id: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=45)
    return jwt.encode({'sub': user_id, 'exp': expires}, get_settings().jwt_secret, algorithm='HS256')


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='Phiên đăng nhập không hợp lệ')
    if not credentials or credentials.scheme.lower() != 'bearer':
        raise unauthorized
    try:
        claims = jwt.decode(credentials.credentials, get_settings().jwt_secret, algorithms=['HS256'])
        user_id = claims.get('sub')
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc
    if not user_id:
        raise unauthorized
    user = db.get(User, user_id)
    if not user:
        raise unauthorized
    return user
