import os
from functools import lru_cache
from pathlib import Path
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Docker publishes PostgreSQL on host port 15432 to avoid collisions with a
    # locally installed PostgreSQL server. Deployments should override this.
    database_url: str = 'postgresql+psycopg://study:study_local_only@127.0.0.1:15432/study_db'
    jwt_secret: str = 'CHANGE_ME_TO_A_LONG_RANDOM_SECRET'
    app_env: str = 'development'
    cors_origins: str = 'http://localhost:8081,http://localhost:19006'
    upload_dir: str = './uploads'
    max_upload_mb: int = 10
    gemini_api_key: str | None = None
    ai_auto_index: bool = False
    ai_connection_verified: bool = False
    embedding_model: str = 'gemini-embedding-2'
    embedding_dimensions: int = 768
    llm_model: str = 'gemini-3.5-flash-lite'
    ai_request_timeout_seconds: float = 45.0
    rag_top_k: int = 6
    rag_min_similarity: float = 0.45
    rag_history_messages: int = 8
    ai_max_output_tokens: int = 1200
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', extra='ignore')

    @property
    def cors_allowed(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]

    @field_validator('embedding_dimensions')
    @classmethod
    def validate_embedding_dimensions(cls, value: int) -> int:
        if value != 768:
            raise ValueError('EMBEDDING_DIMENSIONS must be 768 for migration 0003_phase2_ai')
        return value

    @model_validator(mode='after')
    def reject_default_secret_outside_local(self):
        if self.jwt_secret == 'CHANGE_ME_TO_A_LONG_RANDOM_SECRET' and self.app_env.lower() not in {'development', 'test'}:
            raise ValueError('JWT_SECRET mặc định chỉ được dùng trong development hoặc test')
        return self

    @property
    def ai_enabled(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.strip())

    @property
    def ai_status(self) -> str:
        if not self.ai_enabled:
            return 'not_configured'
        return 'verified' if self.ai_connection_verified else 'configured_not_verified'


@lru_cache
def get_settings() -> Settings:
    # Tests use synthetic environment values and must never load a developer .env.
    return Settings(_env_file=None) if os.getenv('APP_ENV') == 'test' else Settings()
