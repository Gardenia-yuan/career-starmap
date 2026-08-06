from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    database_url: str = "sqlite+aiosqlite:///./jd_source_hub.db"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    redis_event_stream: str = "jd.raw.events"
    redis_cleaning_consumer_group: str = "cleaning-trust-group"
    redis_jd_collected_stream: str = "jd.collected.events"
    redis_jd_consumer_group: str = "jd-downstream-group"
    redis_trend_signal_stream: str = "trend_signal.collected.events"
    redis_trend_consumer_group: str = "trend-downstream-group"
    object_storage_backend: str = "local"
    minio_endpoint: str = "localhost:9000"
    minio_access_key: SecretStr = Field(default=SecretStr("minioadmin"), repr=False)
    minio_secret_key: SecretStr = Field(default=SecretStr("minioadmin"), repr=False)
    minio_bucket: str = "raw-data"
    minio_secure: bool = False
    local_storage_path: Path = Path("./data/raw")
    default_request_timeout: float = 30
    default_max_response_bytes: int = 10_485_760
    default_rate_limit_per_minute: int = 20
    default_max_concurrency: int = 2
    default_max_retries: int = 3
    default_missing_offline_threshold: int = 3
    upload_max_bytes: int = Field(default=500 * 1024 * 1024, gt=0)
    upload_buffered_max_bytes: int = Field(default=25 * 1024 * 1024, gt=0)
    upload_stream_chunk_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    upload_max_uncompressed_bytes: int = Field(default=100 * 1024 * 1024, gt=0)
    upload_max_file_count: int = Field(default=100, gt=0)
    upload_chunk_size: int = Field(default=500, gt=0)
    current_recent_days: int = 365
    jd_board_registry_path: Path = Path("configs/jd_boards.yaml")
    job_family_catalog_path: Path = Path("configs/job_families.yaml")
    github_token: SecretStr | None = Field(default=None, repr=False)
    openalex_api_key: SecretStr | None = Field(default=None, repr=False)
    openalex_mailto: str = ""
    playwright_headless: bool = True
    enable_public_sources: bool = False
    enable_trend_sources: bool = False
    ashby_board_name: str = ""
    ashby_company: str = ""
    enable_boss_live: bool = False
    boss_public_url: str = ""
    boss_keywords: str = ""
    boss_city: str = ""
    run_live_boss_tests: bool = False
    run_live_source_tests: bool = False
    live_public_api_url: str = ""
    live_public_html_list_url: str = ""

    @field_validator("jd_board_registry_path", "job_family_catalog_path")
    @classmethod
    def resolve_project_config_path(cls, value: Path) -> Path:
        """Keep packaged config paths stable when a command runs outside the service root."""
        return value if value.is_absolute() else PROJECT_ROOT / value

    @model_validator(mode="after")
    def validate_upload_limits(self) -> "Settings":
        if self.upload_stream_chunk_bytes > self.upload_max_bytes:
            raise ValueError("upload stream chunk cannot exceed large upload limit")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
