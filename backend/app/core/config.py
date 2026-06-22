from pydantic_settings import BaseSettings
from typing import List
import os


class Settings(BaseSettings):
    # App
    ENVIRONMENT: str = "development"
    SECRET_KEY: str = "change-me-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://stratedge:stratedge_secret@localhost:5432/stratedge"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # Paths
    DATA_DIR: str = "./data"
    PARQUET_DIR: str = "./data/parquet"
    REPORTS_DIR: str = "./data/reports"

    # CORS
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # Rate limiting
    MAX_CONCURRENT_BACKTESTS: int = 4

    # Data
    DEFAULT_CACHE_DAYS: int = 7  # Re-download after this many days

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
