from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = 'postgresql+psycopg://study:study_local_only@localhost:5432/study_db'
    jwt_secret: str = Field(min_length=32)
    cors_origins: str = 'http://localhost:8081,http://localhost:19006'
    session_cookie_samesite: Literal['lax', 'strict', 'none'] = 'lax'
    access_token_ttl_seconds: int = Field(default=900, gt=0, le=900)
    upload_dir: str = './uploads'
    max_upload_mb: int = 10
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', extra='ignore',
                                      hide_input_in_errors=True)

    @property
    def cors_allowed(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
