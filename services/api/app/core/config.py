from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}


class Settings(BaseSettings):
    database_url: str = 'postgresql+psycopg://study:study_local_only@localhost:5432/study_db'
    jwt_secret: str = Field(min_length=32)
    cors_origins: str = 'http://localhost:8081,http://localhost:19006'
    session_cookie_samesite: Literal['lax', 'strict', 'none'] = 'lax'
    access_token_ttl_seconds: int = Field(default=900, gt=0, le=900)
    upload_dir: str = './uploads'
    max_upload_mb: int = 10
    # AI Tutor: tắt mặc định. Bật khi đã chạy server model nội bộ (llama.cpp) trên chính máy này.
    tutor_enabled: bool = False
    tutor_llm_url: str = 'http://127.0.0.1:8085'
    tutor_llm_api_key: SecretStr | None = None
    tutor_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    tutor_max_tokens: int = Field(default=768, ge=64, le=4096)
    tutor_lora_id: int = Field(default=0, ge=0, le=16)
    tutor_selection_path: str | None = None
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', extra='ignore',
                                      hide_input_in_errors=True)

    @field_validator('tutor_llm_url')
    @classmethod
    def loopback_model_server(cls, value: str) -> str:
        # Học liệu riêng tư chỉ được gửi tới server model chạy trên chính máy chủ ứng dụng.
        parts = urlsplit(value.strip())
        if parts.scheme != 'http' or parts.hostname not in LOOPBACK_HOSTS or parts.username or parts.password or parts.query:
            raise ValueError('TUTOR_LLM_URL phải là http://127.0.0.1:<port> hoặc http://localhost:<port>.')
        return value.strip().rstrip('/')

    @property
    def cors_allowed(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
