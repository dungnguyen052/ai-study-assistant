from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import check_password, current_user, hash_password, make_access_token
from app.models import User
from app.schemas.contracts import LoginInput, TokenResponse, UserCreate, UserRead

router = APIRouter()

@router.post('/auth/register', response_model=UserRead, status_code=201, tags=['auth'])
def register(data: UserCreate, db: Session = Depends(get_db)):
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


@router.post('/auth/login', response_model=TokenResponse, tags=['auth'])
def login(data: LoginInput, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(data.email).lower()))
    if not user or not check_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail='Email hoặc mật khẩu không chính xác')
    return TokenResponse(access_token=make_access_token(user.id))


@router.get('/users/me', response_model=UserRead, tags=['auth'])
def me(user: User = Depends(current_user)):
    return user


