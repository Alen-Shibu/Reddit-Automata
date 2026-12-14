from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    database_path: str = "data/opportunity_radar.db"
    cv_storage_dir: str = "cv_uploads"
    cv_encryption_key: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = "opportunity-radar/1.0"
    github_token: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_max_calls_per_day: int | None = Field(default=None, ge=1)
    gemini_max_calls_per_minute: int | None = Field(default=None, ge=1)
    gemini_max_tokens_per_minute: int | None = Field(default=None, ge=1)
    ntfy_base_url: str = "https://ntfy.sh"
    ntfy_topic: str = ""
    ntfy_token: str = ""
    match_threshold: int = Field(default=60, ge=0, le=100)
    max_items_per_source: int = Field(default=100, ge=1, le=500)
    gemini_max_calls_per_run: int = Field(default=20, ge=1, le=200)
    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    def path_from_root(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else ROOT_DIR / path


@lru_cache
def get_settings() -> Settings:
    return Settings()

