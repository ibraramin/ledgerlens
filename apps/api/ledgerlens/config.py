from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. All variables use the ``LL_`` prefix."""

    model_config = SettingsConfigDict(env_prefix="LL_", env_file=".env", extra="ignore")

    app_name: str = "LedgerLens"
    version: str = "0.1.0"
    environment: str = "development"
    database_url: str = (
        "postgresql+psycopg://ledgerlens:ledgerlens@localhost:5433/ledgerlens"
    )
    redis_url: str = "redis://localhost:6380/0"
    storage_dir: Path = Path("./data/blobs")
    max_upload_mb: int = 100
    max_files_per_request: int = 50
    cors_origins: list[str] = ["http://localhost:8088", "http://localhost:5173"]
    celery_eager: bool = False
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
