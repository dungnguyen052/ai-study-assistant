from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import check_password, current_user, hash_password
from app.models import User
from app.schemas.contracts import LoginInput, RefreshInput, SessionInput, SessionResponse, UserCreate, UserRead
from app.services import sessions

router = APIRouter()
Database = Annotated[Session, Depends(get_db)]


@router.post('/auth/register', response_model=UserRead, status_code=201, tags=['auth'])
def register(data: UserCreate, db: Database):
    email = str(data.email).lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail='Email đã được sử dụng')
    user = User(email=email, full_name=data.full_name.strip(), password_hash=hash_password(data.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail='Email đã được sử dụng') from exc
    db.refresh(user)
    return user


@router.post('/auth/login', response_model=SessionResponse, response_model_exclude_none=True, tags=['auth'])
def login(data: LoginInput, request: Request, response: Response, db: Database):
    client = sessions.channel(request, allow_legacy=True)
    user = db.scalar(select(User).where(User.email == str(data.email).lower()))
    if not user or not check_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail='Email hoặc mật khẩu không chính xác')
    return sessions.start_session(db, user, request, response, client)


@router.post('/auth/refresh', response_model=SessionResponse, response_model_exclude_none=True, tags=['auth'])
def refresh(data: RefreshInput, request: Request, response: Response, db: Database):
    client = sessions.channel(request)
    session, user, raw = sessions.rotate(db, sessions.credential(request, client), client, data.attempt, data.session_id)
    return sessions.session_response(response, session, user, raw)


@router.post('/auth/logout', status_code=204, tags=['auth'])
def logout(data: SessionInput, request: Request, response: Response, db: Database):
    client = sessions.channel(request)
    raw = sessions.credential(request, client)
    sessions.revoke(db, raw, client, data.session_id)
    sessions.revoke_with_access(db, request, client, data.session_id)
    db.commit()
    if client == 'web' and (data.session_id is None or sessions.session_id(raw) == data.session_id):
        response.delete_cookie(sessions.COOKIE, path=sessions.COOKIE_PATH, secure=True, httponly=True,
                               samesite=get_settings().session_cookie_samesite)
    response.headers['Cache-Control'] = 'no-store'


@router.get('/users/me', response_model=UserRead, tags=['auth'])
def me(user: Annotated[User, Depends(current_user)]):
    return user


