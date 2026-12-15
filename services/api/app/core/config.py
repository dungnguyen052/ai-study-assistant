import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
GEMINI_HOST = 'generativelanguage.googleapis.com'
GEMINI_MODEL_NAME = re.compile(r'^[a-z0-9][a-z0-9.\-]{0,63}$')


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
    # Đọc ảnh bằng Google Gemini. Để trống: tự bật khi có GEMINI_API_KEY. Khi bật, ảnh người dùng gửi sẽ rời máy chủ tới Google.
    vision_enabled: bool | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = 'gemini-3.5-flash-lite'
    gemini_api_base: str = f'https://{GEMINI_HOST}/v1beta'
    gemini_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    gemini_max_output_tokens: int = Field(default=2048, ge=128, le=8192)
    # Gemini giới hạn 20 MB cho cả request; base64 làm ảnh to thêm khoảng 1/3.
    vision_max_image_mb: int = Field(default=7, ge=1, le=14)
    vision_requests_per_hour: int = Field(default=30, ge=1, le=1000)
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

    @field_validator('tutor_enabled', mode='before')
    @classmethod
    def blank_tutor_is_off(cls, value):
        # TUTOR_ENABLED= (để trống) nghĩa là tắt; scripts/dev.ps1 tự bật khi tìm thấy model trên máy.
        return False if isinstance(value, str) and not value.strip() else value

    @field_validator('vision_enabled', mode='before')
    @classmethod
    def blank_vision_is_auto(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator('gemini_model')
    @classmethod
    def plain_model_name(cls, value: str) -> str:
        # Tên model nằm trong đường dẫn URL nên chỉ nhận ký tự an toàn, ví dụ gemini-3.5-flash-lite.
        value = value.strip()
        if not GEMINI_MODEL_NAME.fullmatch(value):
            raise ValueError('GEMINI_MODEL chỉ gồm chữ thường, số, dấu chấm và gạch ngang, ví dụ gemini-3.5-flash-lite.')
        return value

    @field_validator('gemini_api_base')
    @classmethod
    def google_endpoint(cls, value: str) -> str:
        # Khóa Gemini chỉ được gửi tới máy chủ chính thức của Google qua HTTPS.
        parts = urlsplit(value.strip())
        if parts.scheme != 'https' or parts.hostname != GEMINI_HOST or parts.username or parts.password or parts.query:
            raise ValueError(f'GEMINI_API_BASE phải là https://{GEMINI_HOST}/<phiên bản>.')
        return value.strip().rstrip('/')

    @model_validator(mode='after')
    def vision_needs_key(self) -> 'Settings':
        if self.vision_enabled and not self.has_gemini_key:
            raise ValueError('VISION_ENABLED=true cần GEMINI_API_KEY.')
        return self

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    @property
    def vision_active(self) -> bool:
        """Đọc ảnh chạy khi VISION_ENABLED=true, hoặc khi để trống và đã có GEMINI_API_KEY."""
        return self.has_gemini_key if self.vision_enabled is None else self.vision_enabled

    @property
    def cors_allowed(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
