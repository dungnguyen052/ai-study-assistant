import os
os.environ['DATABASE_URL'] = 'sqlite+pysqlite:///:memory:'
os.environ['JWT_SECRET'] = 'test-secret-do-not-use-outside-tests'
# Test không phụ thuộc .env của máy dev: Tutor luôn tắt trừ khi test tự bật bằng create_app(tutor_engine=...).
os.environ['TUTOR_ENABLED'] = 'false'
os.environ.pop('TUTOR_SELECTION_PATH', None)
os.environ.pop('TUTOR_LLM_API_KEY', None)
os.environ['VISION_ENABLED'] = 'false'
os.environ.pop('GEMINI_API_KEY', None)
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.core.database import Base, get_db
from app.main import app


@pytest.fixture
def client():
    test_engine = create_engine('sqlite+pysqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(test_engine)

    def override_db():
        with Session(test_engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    test_engine.dispose()
