from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Port Said University Exam System API"
    app_version: str = "0.4.0"
    database_url: str
    cors_origins: str = "http://localhost:5173"
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=5, le=1440)
    answer_sheet_storage_dir: Path = Path("/var/lib/portsaid-exam/answer-sheets")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
