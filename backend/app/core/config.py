from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_JWT_SECRET = "dev-secret-change-me"
_DEFAULT_PASSWORD = "change-me"


class Settings(BaseSettings):
    """App settings, read from environment variables or `.env` (repo root or backend/)."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "hw-doc-agent"
    environment: str = "development"

    database_url: str = "postgresql+psycopg://hwdoc:hwdoc@localhost:5433/hwdoc"

    storage_dir: Path = Path("./data/storage")
    max_upload_mb: int = 200

    cors_origins: list[str] = ["http://localhost:5173"]

    auth_username: str = "admin"
    auth_password: str = _DEFAULT_PASSWORD
    jwt_secret: str = _DEFAULT_JWT_SECRET
    jwt_expiry_minutes: int = 720

    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = "qwen3-14b"
    vlm_base_url: str | None = None
    vlm_api_key: str | None = None  # default: LLM_API_KEY (one key for both Kaggle servers)
    vlm_model: str = "qwen2.5-vl-7b"
    vlm_timeout_seconds: float = 300.0
    vlm_max_tokens: int = 1500
    vlm_max_side: int = 1280  # px of the whole-board image sent to the vision model
    vlm_zoom: bool = True  # re-read every part from a full-resolution close-up
    llm_timeout_seconds: float = 180.0
    llm_max_tokens: int = 1200
    llm_temperature: float = 0.3

    # Optional embeddings endpoint (OpenAI-compatible /embeddings), e.g. Ollama with
    # nomic-embed-text. Without it, retrieval uses Postgres full-text search only.
    embed_base_url: str | None = None
    embed_api_key: str | None = None
    embed_model: str = "nomic-embed-text"

    worker_poll_seconds: float = 2.0
    job_heartbeat_timeout_seconds: int = 300
    llm_health_check_seconds: int = 30

    @model_validator(mode="after")
    def _refuse_dev_secrets_in_production(self) -> "Settings":
        if self.environment == "production" and (
            self.jwt_secret == _DEFAULT_JWT_SECRET or self.auth_password == _DEFAULT_PASSWORD
        ):
            raise ValueError("Set JWT_SECRET and AUTH_PASSWORD before running in production")
        return self

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
