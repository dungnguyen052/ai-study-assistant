from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Docker publishes PostgreSQL on host port 15432 to avoid collisions with a
    # locally installed PostgreSQL server. Deployments should override this.
    database_url: str = 'postgresql+psycopg://study:study_local_only@localhost:15432/study_db'
    jwt_secret: str = 'CHANGE_ME_TO_A_LONG_RANDOM_SECRET'
    cors_origins: str = 'http://localhost:8081,http://localhost:19006'
    upload_dir: str = './uploads'
    max_upload_mb: int = 10
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', extra='ignore')

    @property
    def cors_allowed(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(',') if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
